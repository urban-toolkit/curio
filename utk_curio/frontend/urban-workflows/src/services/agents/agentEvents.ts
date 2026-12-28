/**
 * The three window events the agent surfaces speak through (memo dev/142, F1 —
 * formerly `utils/agentCanvasEvents.ts` and half of `utils/agentCatalogEvents.ts`).
 *
 * Canvas bridge events (memo dev/48 §3.3): the server writes the dataflow; these
 * carry the same mutation to the LIVE React Flow canvas, so the next canvas
 * save re-posts the same state instead of silently clobbering it. An agent's
 * change lands on the server through the dataflow's doc, so a canvas the doc
 * binds has it already: its mutation is marked `landed`, which only a canvas no
 * doc binds takes (its tab's join has not come yet, or was refused, or the
 * dataflow is open without collaboration). There, a change the agent landed
 * in steps (a new node dragged in, a plan a step at a time) plays each step
 * as the room's tabs saw it: its drag, then its mutation, one change after
 * another. A canvas the doc binds takes from the mutation only what the
 * doc does not carry: in the tab whose chat asked for the change
 * (`byThisTab`), the automatic run new widget values ask for, as a value set
 * in that tab asks for it, the record of the outputs a pinned tile reads,
 * and the tags of a view an agent selected in.
 * The server's answer or stream is the only payload source: the bridge never
 * re-derives it. The catalog and dock refresh signals mirror the dataset
 * catalog's refresh-event convention: dispatched after an install/uninstall or
 * attach/detach so the palette and the dock re-read without a page reload.
 */

import type {
  AgentAppliedScenario,
  AgentDataPoolSetting,
  AgentNodeSettings,
  AgentPlanWidget,
  AgentSimpleVisSetting,
} from "./types/proposal";
import { agentsSeenThroughAwareness, holdAgentsOfChange } from "../../providers/collab/agentHolds";
import { playChangeDrag } from "../../providers/collab/agentDrags";

export type AgentCreatedNode = {
  id: string;
  /** Canonical unversioned template id (``<packageId>/<templateId>``). */
  type: string;
  content: string;
  goal?: string;
  x: number;
  y: number;
  /** dev/89: optional display title the apply persisted on the spec node. */
  title?: string;
  /** The name of the agent that wrote the node, which a node it adds with
   * code starts its Provenance history named after. Never saved on the node. */
  agent?: string;
  /** dev/89: canonical persisted appearance (normalized by the backend's
   * shared node-appearance utility) — carried into live ``data.appearance``
   * so the next canvas save round-trips it. #662: the same for the node's
   * widgets, a Spatial Join's operation and output among them, and, on a
   * copy, its lineage (``data.widgets``, ``data.copiedFrom``), for a Data Pool
   * its modes (``data.dataPool``) and for a Simple View its image column
   * (``data.simpleVis``). */
  metadata?: {
    appearance?: { backgroundColor?: string };
    widgets?: AgentPlanWidget[];
    copiedFrom?: string[];
    dataPool?: AgentDataPoolSetting;
    simpleVis?: AgentSimpleVisSetting;
  };
};

/** A connection an agent's change drew. */
export type AgentCreatedEdge = {
  id: string;
  source: string;
  target: string;
  /** dev/67-3: explicit handles from the apply (input circles in_N). */
  sourceHandle?: string;
  targetHandle?: string;
  /** dev/112: `"Interaction"` for a Trill feedback edge (in/out both ends). */
  type?: string;
};

/** A tile of the dashboard an agent's change pinned, unpinned, placed or
 * sized, or its Undo put back: each field it changed on the node, null where
 * the Undo took the field out again. */
export type AgentDashboardTile = {
  id: string;
  dashboardPinned?: boolean | null;
  dashboardX?: number | null;
  dashboardY?: number | null;
  dashboardWidth?: number | null;
  dashboardHeight?: number | null;
};

/** A canvas mutation. `landed`: an agent's change (or its Undo), which the
 * server wrote into the dataflow's doc, so a canvas the doc binds holds it.
 * `byThisTab`: a landed change this tab asked for, in its chat, or its Undo
 * clicked here, which this tab runs as a change made here when it gives
 * widgets new values, and whose pins' outputs and selection's tags it alone
 * writes. `undone`: the mutation is the Undo's, clicked here. */
export type AgentCanvasMutation = AgentCanvasMutationBody & { landed?: boolean; byThisTab?: boolean; undone?: boolean };

type AgentCanvasMutationBody =
  | {
      /** The dashboard's tiles, as the pin in a node's header and the
       * dashboard's Save layout change them. */
      kind: "dashboard-pins-applied";
      tiles: AgentDashboardTile[];
    }
  | {
      /** An agent's selection in the view *view* of the node *nodeId* (`*`
       * for its one view, else an Autark view's `id`), put in, replaced or
       * taken off by the change *changeId*, or by its Undo. Every tab's view
       * takes the entry from the dataflow's doc; the tab that asked writes
       * the view's selection tags once (`writeAgentSelectionTags`). */
      kind: "node-selection-applied";
      nodeId: string;
      view: string;
      changeId: string;
    }
  | {
      kind: "node-created";
      node: AgentCreatedNode;
      /** The connections it arrives with, from the nodes that feed it. */
      edges?: AgentCreatedEdge[];
    }
  | {
      kind: "node-content-applied";
      nodeId: string;
      content: string;
      /** The name of the agent that wrote the content, which a node that
       * keeps a history of its changes names the entry after. */
      agent?: string;
    }
  | {
      /** An applied change of an existing node's settings: the live node
       * takes each through its own setter, as a pick in it would
       * (`utils/nodeSettingsWriters`). */
      kind: "node-settings-applied";
      nodeId: string;
      settings: AgentNodeSettings;
    }
  | {
      /** A node's Save output, turned on by an agent or put back by its
       * Undo: the live node takes it as its header's toggle sets it. */
      kind: "node-save-output-applied";
      nodeId: string;
      saveOutputDataset: boolean;
    }
  | {
      /** dev/52: a whole applied plan graph — bulk nodes + edges, then a
       * fit. dev/59: removals apply FIRST (the live graph drops victims
       * before inserts wire to survivors). */
      kind: "graph-created";
      planId: string;
      /** One step of the plan, as it landed, by its place in the plan: a
       *  canvas no doc binds takes a plan a step at a time. */
      step?: number;
      nodes: AgentCreatedNode[];
      edges: AgentCreatedEdge[];
      removedNodeIds?: string[];
      removedEdgeIds?: string[];
      /** #662: the scenarios the plan saved, joined to the canvas's: a new
       *  one added, one already there (the plan put nodes in its box, or a
       *  copy of it, or its Undo put it back) taking the place of the canvas's. */
      scenarios?: AgentAppliedScenario[];
      /** On an Undo's mutation, the scenarios the plan saved, which leave. */
      removedScenarioIds?: string[];
      /** Outcomes lists by scenario id, each set on the canvas's scenario of
       *  that id, which keeps everything else as it is: on a plan's step, an
       *  empty list its connections filled or a list its removals cut, of a
       *  scenario it did not save or put nodes in, which it changed in
       *  nothing else; on the Undo's mutation of a plan that did not write
       *  the scenarios, the lists it gave back as they were before the plan,
       *  as its write holds them. */
      scenarioOutcomes?: Record<string, string[]>;
      /** Nodes already on the canvas, each at its new place by its id: on a
       *  plan's step, those it took into a scenario's box, under the box's
       *  nodes; on its Undo's mutation, the same nodes back where they were. */
      movedNodes?: Array<{ id: string; x: number; y: number }>;
      /** The dataflow's goal: the one the plan gave a dataflow that had
       *  none, which a canvas takes while its own goal is still empty or
       *  only whitespace, or the one its Undo put back. */
      task?: string;
      /** On an Undo's mutation, the goal the plan set, which it takes back:
       *  a canvas takes `task` only while its own goal still reads this. */
      goalSet?: string;
    }
  | {
      /** Nodes and connections that leave: a node an agent added, undone,
       * or a scenario it copied, with its nodes. Idempotent per plan id. */
      kind: "plan-removals";
      planId: string;
      removedNodeIds: string[];
      removedEdgeIds: string[];
      /** The scenarios that leave with them: a copy of one, undone. */
      removedScenarioIds?: string[];
    }
  | {
      /** dev/89: an applied package draft — the promoted package's dirName
       * plus its requested nodes. The handler refreshes the package registry
       * BEFORE painting the nodes (registry-before-canvas: a descriptor must
       * resolve before UniversalNode renders it). Idempotent per artifact. */
      kind: "package-nodes-created";
      artifactDigest: string;
      packageDir: string;
      nodes: AgentCreatedNode[];
    };

export const AGENT_CANVAS_MUTATION_EVENT = "curio:agent-canvas-mutation";

export function notifyAgentCanvasMutation(mutation: AgentCanvasMutation): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<AgentCanvasMutation>(AGENT_CANVAS_MUTATION_EVENT, { detail: mutation }),
  );
}

const MUTATION_KINDS = new Set([
  "dashboard-pins-applied",
  "node-selection-applied",
  "node-created",
  "node-content-applied",
  "node-settings-applied",
  "node-save-output-applied",
  "graph-created",
  "plan-removals",
  "package-nodes-created",
]);

function isMutation(value: unknown): value is AgentCanvasMutation {
  return Boolean(value) && typeof value === "object" && MUTATION_KINDS.has(String((value as { kind?: unknown }).kind));
}

/**
 * The canvas mutations of an agent's change that landed, or of its Undo, as a
 * run's `change` event, a blocking run's `changes` and the Undo answer carry
 * them (one mutation or a list): each dispatched marked `landed`, which a
 * canvas no doc binds takes, and `byThisTab` when this tab asked for the
 * change or clicked its Undo (*byThisTab*), and `undone` when *undone*, the
 * Undo's. Anything else is skipped. Returns how many it dispatched.
 */
export function notifyAgentChangesLanded(canvas: unknown, byThisTab = false, undone = false): number {
  const mutations = (Array.isArray(canvas) ? canvas : [canvas]).filter(isMutation);
  for (const mutation of mutations) {
    notifyAgentCanvasMutation({
      ...mutation, landed: true, ...(byThisTab ? { byThisTab: true } : {}), ...(undone ? { undone: true } : {}),
    });
  }
  return mutations.length;
}

/** What a canvas no doc binds still has to play of the changes that landed,
 * in order: each a drag to play first, or none, then what lands. */
const toPlay: Array<{ dragged?: unknown; land: () => void }> = [];
let playing = false;

function playNext(): void {
  const next = toPlay.shift();
  if (!next) {
    playing = false;
    return;
  }
  playing = true;
  const land = () => {
    try {
      next.land();
    } finally {
      playNext();
    }
  };
  if (next.dragged) playChangeDrag(next.dragged, land);
  else land();
}

/** A run's stream event, when it says a change landed: its canvas mutations
 * go to the canvas bridge (`notifyAgentChangesLanded`). A canvas the dataflow's
 * doc binds saw the agent's drags and writes through the doc's awareness, and
 * has the change: it takes the whole change at once. On a canvas no doc binds,
 * the change plays as the room's tabs saw it, after the changes before it:
 * each of its `steps` in turn, the agent's drag first when the step had one
 * (`playChangeDrag`), then the step's mutation; and the nodes the agent wrote
 * show what it wrote just before they land, as its state in the room said it
 * (`writing`, `providers/collab/agentHolds`). *byThisTab*: the change is of an
 * ask this tab sent (`notifyAgentChangesLanded`). True when it was one. */
export function bridgeLandedChangeEvent(name: string, payload: Record<string, unknown>, byThisTab = false): boolean {
  if (name !== "change") return false;
  if (agentsSeenThroughAwareness()) {
    holdAgentsOfChange(payload.writing);
    notifyAgentChangesLanded(payload.canvas, byThisTab);
    return true;
  }
  const steps = Array.isArray(payload.steps) ? (payload.steps as Array<Record<string, unknown>>) : null;
  if (steps && steps.length > 0) {
    steps.forEach((step, i) =>
      toPlay.push({
        dragged: step?.dragged,
        land: () => {
          if (i === 0) holdAgentsOfChange(payload.writing);
          notifyAgentChangesLanded(step?.canvas, byThisTab);
        },
      }),
    );
  } else {
    toPlay.push({
      land: () => {
        holdAgentsOfChange(payload.writing);
        notifyAgentChangesLanded(payload.canvas, byThisTab);
      },
    });
  }
  if (!playing) playNext();
  return true;
}

export function subscribeAgentCanvasMutations(
  listener: (mutation: AgentCanvasMutation) => void,
): () => void {
  if (typeof window === "undefined") return () => undefined;
  const handler = (event: Event) => {
    const detail = (event as CustomEvent<AgentCanvasMutation>).detail;
    if (isMutation(detail)) listener(detail);
  };
  window.addEventListener(AGENT_CANVAS_MUTATION_EVENT, handler);
  return () => window.removeEventListener(AGENT_CANVAS_MUTATION_EVENT, handler);
}

/**
 * Lightweight refresh signal for the AGENTS tools-panel palette, mirroring the
 * dataset catalog's refresh-event convention. The catalog drawer dispatches this
 * after an install/uninstall so the palette re-reads the project lockfile without
 * a page reload; the palette subscribes.
 */
export const AGENT_CATALOG_REFRESH_EVENT = "curio:agent-catalog-refresh";

export function notifyAgentCatalogRefresh(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AGENT_CATALOG_REFRESH_EVENT));
  }
}

/** Refresh signal for the attachment dock, dispatched after attach/detach so the
 * dock re-reads the project's attachments without a reload. */
export const AGENT_DOCK_REFRESH_EVENT = "curio:agent-dock-refresh";

export function notifyAgentDockRefresh(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AGENT_DOCK_REFRESH_EVENT));
  }
}
