import { TrillGenerator } from "../../TrillGenerator";
import type { AgentAttachment } from "./types";
import { incomingSourceIds } from "../../utils/nodeEmptyState";
import {
  type Feeder,
  storeOutputFor,
  summarizeNodeInput,
  summarizeNodeOutput,
} from "../../utils/nodeRuntimeSummary";
import type { LiveSelection } from "../../utils/references/viewSelections";

/**
 * The live-canvas grounded-context composer (memo dev/44).
 *
 * Attachment runs carry the inputs their manifests declare (`inputs.reads`,
 * dev/38) exactly as the legacy call sites pushed them — composed from the
 * LIVE ReactFlow state on every send, so unsaved/new nodes are covered and
 * stale values are structurally impossible. The result rides the run
 * request's ephemeral `context` field: never persisted, never replayed.
 *
 * The dataflow itself is not among them. For `graphContext`,
 * `dataflowContext`, and `targetContext` away from a node, the server adds
 * the dataflow's graph, read from the dataflow as it is now, unsaved nodes
 * included, with each node's code left out (`turns/canvas_context.py`): an
 * agent reads a node's code with node.read. On a node, `targetContext` is that
 * node's snapshot, which keeps its code.
 *
 * Every agent assembles generic per-read fragments (canonical labels from its
 * legacy site) in the manifest's declared order. Reads with no chat-time source
 * (`connectionSide`, `keywords`, `currentTask`, `userMessage` — the user's
 * message carries the intent) are omitted, per the dev/44 audit table.
 */

export interface AgentCanvasState {
  nodes: unknown[];
  edges: unknown[];
  workflowName: string;
  workflowGoal: string;
  /** dev/129 (porting dev/111): the FlowProvider's produced artifacts, so
   *  `current_output` can name one. Optional — every other caller is
   *  unchanged. */
  outputs?: Array<{ nodeId?: string; output?: unknown }>;
  /** The asker's live selections, which their tab alone holds
   *  (`viewSelections.liveSelections`): what `externalSelection` composes. */
  selections?: LiveSelection[];
}

type TrillNode = {
  id?: string;
  content?: string;
  type?: string;
  goal?: string;
  metadata?: { widgets?: Array<{ name?: unknown }> };
};

/** The names of the widgets a Trill node declares. */
function widgetNames(node: TrillNode): string[] {
  const widgets = node.metadata?.widgets;
  if (!Array.isArray(widgets)) return [];
  return widgets.flatMap((widget) => (typeof widget?.name === "string" && widget.name ? [widget.name] : []));
}

/** The canvas as Trill, which the reads of one node take that node from. */
function liveTrill(canvas: AgentCanvasState): { dataflow?: { nodes?: TrillNode[] } } {
  return TrillGenerator.generateTrill(canvas.nodes, canvas.edges, canvas.workflowName, canvas.workflowGoal);
}

/** The LIVE ReactFlow node (its `data` carries input/output state), or null. */
function findLiveNode(
  nodes: unknown[],
  nodeId: string,
): { data?: Record<string, unknown> } | null {
  if (!Array.isArray(nodes)) return null;
  const found = nodes.find(
    (n) => (n as { id?: string } | null)?.id === nodeId,
  ) as { data?: Record<string, unknown> } | undefined;
  return found ?? null;
}

function targetNodeId(attachment: AgentAttachment): string | null {
  return attachment.target.kind === "node" ? (attachment.target.targetId ?? null) : null;
}

function findTrillNode(trill: ReturnType<typeof liveTrill>, nodeId: string | null): TrillNode | null {
  if (!nodeId) return null;
  return trill.dataflow?.nodes?.find((n) => n.id === nodeId) ?? null;
}

/**
 * The nodes feeding *nodeId*, as its body asks when it has nothing to show
 * (`incomingSourceIds`: data edges only, once each in the canvas's order),
 * with the ids, types and widgets the Trill gives them and their live state.
 * With them, a node with no input yet says what it waits for, not that nothing
 * feeds it, and a node says which widgets set what it reads.
 */
function feedersOf(
  trill: ReturnType<typeof liveTrill>,
  canvas: AgentCanvasState,
  nodeId: string,
): Feeder[] {
  const edges = (Array.isArray(canvas.edges) ? canvas.edges : []) as Parameters<typeof incomingSourceIds>[0];
  return incomingSourceIds(edges, nodeId).flatMap((id) => {
    const node = findTrillNode(trill, id);
    if (!node) return [];
    return [{
      id,
      type: node.type ?? "",
      data: findLiveNode(canvas.nodes, id)?.data,
      storeOutput: storeOutputFor(canvas.outputs, id),
      widgets: widgetNames(node),
    }];
  });
}

/** Generic per-read fragments (canonical labels from the legacy call sites). */
function readFragment(
  read: string,
  attachment: AgentAttachment,
  canvas: AgentCanvasState,
): string | null {
  const nodeId = targetNodeId(attachment);
  switch (read) {
    case "dataflowContext":
    case "graphContext":
      // The dataflow's graph, nodes and edges, unsaved ones included: the
      // server adds it from the dataflow as it is now, each node's code left
      // out (turns/canvas_context.py), so a tab sends none of it.
      return null;
    case "nodeId":
      return nodeId ? "Node ID: " + nodeId : null;
    case "subtask": {
      const node = findTrillNode(liveTrill(canvas), nodeId);
      return node?.goal ? "Subtask: " + node.goal : null;
    }
    case "workflowGoal":
      return canvas.workflowGoal ? "Task: " + canvas.workflowGoal : null;
    case "connectionSide": {
      // Only an agent attached to a connection has a side. The Node Builder's
      // chat suggests nodes for the input side or the output side of a node,
      // so name both ends in those terms rather than inventing a
      // source/target framing the prompt does not use.
      if (attachment.target.kind !== "connection") return null;
      const edge = (canvas.edges as { id?: string; source?: string; target?: string }[])
        .find((e) => e?.id === attachment.target.targetId);
      if (!edge?.source || !edge?.target) return null;
      return (
        "Connection: the output of node " + edge.source +
        " into the input of node " + edge.target
      );
    }
    case "nodeContext": {
      const trill = liveTrill(canvas);
      const node = findTrillNode(trill, nodeId);
      if (!node) return null;
      // dev/111, ported here by dev/129: these two were sent EMPTY, so every
      // agent asked about a node was told nothing about what it received or
      // produced. They now carry a bounded, truthful runtime summary — never
      // the output's content.
      const live = nodeId ? findLiveNode(canvas.nodes, nodeId) : null;
      return JSON.stringify({
        id: node.id,
        type: node.type ?? "",
        content: node.content ?? "",
        current_input: live ? summarizeNodeInput(live.data, feedersOf(trill, canvas, nodeId ?? "")) : "",
        current_output: live
          ? summarizeNodeOutput(live.data, storeOutputFor(canvas.outputs, nodeId ?? ""))
          : "",
      });
    }
    case "codeContext":
    case "nodeContent": {
      const node = findTrillNode(liveTrill(canvas), nodeId);
      return node?.content ? "Node content: " + node.content : null;
    }
    case "nodeType": {
      const node = findTrillNode(liveTrill(canvas), nodeId);
      return node?.type ? "Node type: " + node.type : null;
    }
    // dev/67-2: the P5 composites' declared reads have producers: the mission
    // here, and the dataflow's graph on the server (graphContext above).
    case "mission": {
      const parts = [
        canvas.workflowName ? "Workflow: " + canvas.workflowName : null,
        canvas.workflowGoal ? "Mission: " + canvas.workflowGoal : null,
      ].filter((p): p is string => p != null);
      return parts.length ? parts.join("\n") : null;
    }
    case "installedTemplates":
      // RETIRED (memo dev/93 D3/commit 4). This used to compose "Installed
      // node templates" from the client registry's palette — and the server
      // already appends the authoritative "Available node templates" roster to
      // the same run. Two lists, two headings, two spellings (the client keys
      // descriptors VERSIONED, the server's roster is unversioned) and two
      // scopes: the palette can name templates this PROJECT cannot
      // instantiate. A Dataflow Builder quoted `curio.builtin/data-loading@1`
      // from this list, was refused by the plan validator, and looped. The
      // server block is now gated on every grant that declares this read, so
      // dropping the producer removes the contradiction without leaving any
      // agent roster-less. The declared read stays on the manifests (no
      // manifest churn); it simply composes nothing.
      return null;
    case "nodeIntent": {
      const node = findTrillNode(liveTrill(canvas), nodeId);
      return node?.goal ? "Node intent: " + node.goal : null;
    }
    case "targetContext": {
      // A node target: that node's snapshot, its code included. Any other
      // target: the dataflow's graph, which the server adds.
      if (nodeId) {
        const trill = liveTrill(canvas);
        const node = findTrillNode(trill, nodeId);
        if (!node) return null;
        // dev/135: the snapshot used to be {id, type, goal, content} — no
        // runtime state at all — so the Node Builder attached to a node that
        // was visibly RED replied "since the node has never been executed…"
        // (the owner's `a29d1ad8`). It was an accurate report of an empty
        // context. The live summary rides both node reads now, in the same
        // words `nodeContext` and the server's own composer use.
        const live = findLiveNode(canvas.nodes, nodeId);
        return (
          "Target node: " +
          JSON.stringify({
            id: node.id,
            type: node.type ?? "",
            goal: node.goal ?? "",
            content: node.content ?? "",
            current_input: live ? summarizeNodeInput(live.data, feedersOf(trill, canvas, nodeId)) : "",
            current_output: live
              ? summarizeNodeOutput(live.data, storeOutputFor(canvas.outputs, nodeId))
              : "",
          })
        );
      }
      return null;
    }
    case "externalSelection": {
      // What the asker selected in charts and maps, which no server holds:
      // each view's node, its view, the field that names its rows or its map
      // tiles, which of the node's inputs the rows are of, when the view can
      // tell, how many there are and the first of their keys.
      const selections = canvas.selections ?? [];
      return selections.length ? "Selections in the user's views: " + JSON.stringify(selections) : null;
    }
    default:
      // connectionSide / keywords / currentTask / userMessage / catalog
      // (tool-served — catalog.search is the truth): no chat-time source;
      // dev/44 audit table + dev/67-2 §3.
      return null;
  }
}

/**
 * Compose the run's grounded context for one attachment, or `null` when the
 * agent declares nothing a tab composes (e.g. only `userMessage`, or only the
 * dataflow's graph, which the server adds).
 */
export function composeAgentRunContext(
  attachment: AgentAttachment,
  canvas: AgentCanvasState,
): string | null {
  const fragments = (attachment.reads ?? [])
    .map((read) => readFragment(read, attachment, canvas))
    .filter((f): f is string => f != null);
  return fragments.length ? fragments.join("\n") : null;
}
