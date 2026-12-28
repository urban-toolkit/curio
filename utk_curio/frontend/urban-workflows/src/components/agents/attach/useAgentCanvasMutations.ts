import { useEffect, useRef } from "react";
import { useReactFlow } from "reactflow";
import { useCode } from "../../../hook/useCode";
import { useFlowContext } from "../../../providers/FlowProvider";
import { useProvenanceContext } from "../../../providers/ProvenanceProvider";
import { useNotebookViewContext } from "../../../providers/flow/notebookViewContext";
import { fitViewWithMenuOffset } from "../../../utils/fitViewWithMenuOffset";
import {
  AgentCanvasMutation,
  AgentCreatedEdge,
  AgentCreatedNode,
  AgentDashboardTile,
  subscribeAgentCanvasMutations,
} from "../../../services/agents";
import { refreshPackageRegistry } from "../../../registry/packageRegistryBootstrap";
import {
  getCurrentProjectPackages,
  setCurrentProjectPackages,
} from "../../../registry/projectPackagesStore";
import { EdgeType } from "../../../constants";
import { interactionHandleOr } from "../../../contracts/interactionEdges";
import { normalizeWidgets } from "../../../utils/widgets/widgetModel";
import { settingsChangeOutput } from "../../../utils/nodeSettingsWriters";
import { dataPoolFromSpec } from "../../../utils/dataPoolSpec";
import { lineageFromSpec } from "../../../utils/scenarios/duplicateSelection";
import { joinScenarios } from "../../../utils/scenarios/scenarioEdits";
import type { Scenario } from "../../../utils/scenarios/scenarioModel";

// Approximate node footprint for viewport centering — the node isn't measured
// yet at insert time; half-extent offsets are all setCenter needs.
const NODE_CENTER_X = 175;
const NODE_CENTER_Y = 100;
const CENTER_ANIMATION_MS = 400;

/** A tile's place and size, as the dashboard's Save layout writes them. */
const TILE_PLACE_FIELDS = ["dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"] as const;
/** How the tab that asked for an agent's change of the dashboard's pins, or
 * pressed its Undo, waits for the dataflow's doc to bring them to its nodes
 * before it records the outputs the tiles read: a look every 100 ms, 50 at
 * most, then the record all the same. */
const PINS_SHOWN_POLL_MS = 100;
const PINS_SHOWN_LOOKS = 50;

/**
 * Canvas-side listener of the canvas bridge (memos dev/48 §3.3, dev/51).
 *
 * Mounted where React Flow is reachable (the {@link AgentDockOverlay}). A
 * mutation marked `landed` (an agent's change, or its Undo) is already in the
 * dataflow's doc: a canvas the doc binds takes it from there, and this listener
 * only files its history entry and frames the view.
 * - ``node-created`` → insert the applied node into the LIVE graph through
 *   the existing `useCode.createCodeNode` factory (same interpreters and
 *   callbacks as a palette drop) with the SERVER-minted id, and the
 *   connections it arrives with, as a plan's are inserted, then **center the
 *   viewport on it** — the backend places new nodes right of the whole graph
 *   extent, which is usually off-screen (dev/51 defect 1: the node existed
 *   but out of view, and only the load-time fitView made it visible). A node
 *   the apply names its agent on, added with code, starts its Provenance
 *   history with an edit named after that agent.
 * - ``node-content-applied`` → `FlowProvider.applyNodeContent` (provider
 *   state — dev/51 defect 2: direct RF-store writes are clobbered by the
 *   controlled re-sync and never reached the serializer or editor), with the
 *   name of the agent that wrote it, which a node keeping a history of its
 *   changes names the entry after.
 * - ``node-settings-applied`` → `FlowProvider.applyNodeSettings`, which hands
 *   each setting to the node's own setter (`utils/nodeSettingsWriters`).
 * - ``node-save-output-applied`` → the node's Save output into its data, as
 *   the toggle in its header sets it. The node's next run keeps its output:
 *   the one it holds now, made before the change, is not recorded.
 * - ``dashboard-pins-applied`` → each tile's place and size into its node's
 *   data, then its pin through `FlowProvider.setPinForDashboard`, as the pin
 *   in its header takes it. On a canvas the doc binds too, the tab that asked
 *   for it, or pressed its Undo, records the outputs the tiles read once its
 *   nodes show the pins, as a pin does (`recordOutputsSoon`, which records
 *   only on the owner's canvas).
 * - ``node-selection-applied`` → nothing on the canvas, whose views take an
 *   agent's selection from the dataflow's doc; the tab that asked for it, or
 *   pressed its Undo, writes the view's tags once
 *   (`FlowProvider.writeAgentSelectionTags`).
 *
 * Idempotent per node id at two levels (dev/51 defect 3): a processed-ids ref
 * catches re-fired events before the store has synced, and the live-graph
 * check catches replays across remounts.
 */
/** dev/112: ONE materialization of an applied spec edge for the live canvas —
 * parity with loadTrill's `add_edge` (useCode): a Trill `Interaction` edge is
 * bidirectional with arrows both ends, on the interaction handles it names (a
 * view's among them), else a node's own (contracts/interactionEdges); a data
 * edge keeps the explicit handles the plan assigned (input circles, dev/67-3). */
function appliedEdgeToCanvasEdge(edge: AgentCreatedEdge) {
  const interaction = edge.type === "Interaction";
  return {
    id: edge.id,
    source: edge.source,
    target: edge.target,
    sourceHandle: interaction ? interactionHandleOr(edge.sourceHandle) : edge.sourceHandle ?? "out",
    targetHandle: interaction ? interactionHandleOr(edge.targetHandle) : edge.targetHandle ?? "in",
    type: interaction ? EdgeType.BIDIRECTIONAL_EDGE : EdgeType.UNIDIRECTIONAL_EDGE,
    markerEnd: { type: "arrow" },
    ...(interaction ? { markerStart: { type: "arrow" } } : {}),
    // Parity with loadTrill's add_edge (dev/58): the edge components read
    // display flags off `data` — it must always exist.
    data: {},
  };
}

export function useAgentCanvasMutations(): void {
  const { createCodeNode } = useCode();
  const {
    applyNodeContent, applyNodeSettings, onNodesChange, onEdgesChange, handOverAlongEdges, applyReviewedRemovals,
    scenarios, setScenarios, workflowGoal, workflowGoalRef, setWorkflowGoal, dataflowDoc, requestAutoRun,
    setPinForDashboard, updateDataNode, markDirty, recordOutputsSoon, writeAgentSelectionTags,
  } = useFlowContext();
  const { agentEditProv } = useProvenanceContext();
  const { reveal } = useNotebookViewContext();
  const reactFlow = useReactFlow();
  const { getNodes, setCenter, getZoom } = reactFlow;
  // The connections the canvas holds already are not added again: on a
  // canvas bound to the dataflow's doc, the server's write of an applied
  // plan reaches it through the doc, and can come before the apply's answer.
  const notOnCanvas = <E extends { id: string }>(edges: E[]): E[] => {
    const live = new Set(reactFlow.getEdges().map((e) => e.id));
    return edges.filter((edge) => !live.has(edge.id));
  };
  // Event-level idempotence: survives the store-sync lag between an insert
  // and the next controlled re-render.
  const processedRef = useRef<Set<string>>(new Set());
  // The subscription is registered once; the handler reads live refs.
  const handlerRef = useRef<(mutation: AgentCanvasMutation) => void>(() => undefined);

  const insertNode = (node: AgentCreatedNode) => {
    // #662: read as a load reads them (loadTrill), so the live node holds
    // what the spec does and the next save writes them back.
    const widgets = normalizeWidgets(node.metadata?.widgets);
    const copiedFrom = lineageFromSpec(node.metadata?.copiedFrom);
    // A Data Pool's modes, the ones that name a mode, and a Simple View's
    // image column, as loadTrill reads them.
    const dataPool = dataPoolFromSpec(node.metadata?.dataPool);
    const simpleVis = node.metadata?.simpleVis;
    createCodeNode(node.type, {
      nodeId: node.id,
      code: node.content,
      goal: node.goal ?? "",
      position: { x: node.x, y: node.y },
      // dev/89: the typed appearance/title round-trip — the applied spec
      // values reach live data so the next save re-persists them.
      appearance: node.metadata?.appearance,
      title: node.title,
      ...(widgets.length ? { widgets } : {}),
      ...(copiedFrom.length ? { copiedFrom } : {}),
      ...(dataPool ? { dataPool } : {}),
      ...(simpleVis ? { simpleVis } : {}),
    });
    // Code an agent wrote starts the node's history, an edit named after the
    // agent, as its applied change to a node's code is named. Only a node.create
    // or package draft apply names the agent: a plan's node gets no entry, even
    // when its template's starter is its code, and the code later written into
    // it is its first edit. On a canvas bound to the dataflow's doc nothing is
    // filed here: the server's history names the agent in the version its
    // change made.
    if (node.agent && typeof node.content === "string" && node.content.trim()) {
      agentEditProv(node.id, node.content, node.agent);
    }
  };

  // The connections a change drew, a plan's or a new node's. dev/67-3: the
  // apply assigns real handles (input circles in_N), passed through; dev/112:
  // interaction edges become bidirectional. A new node wired to a node that
  // already ran gets its result, as along a drawn connection: a plot added to
  // a run dataflow draws. (A canvas the doc binds connects the doc's new edges
  // through onConnect, which hands it over there.)
  const insertEdges = (edges: AgentCreatedEdge[]) => {
    const added = notOnCanvas(edges).map(appliedEdgeToCanvasEdge);
    onEdgesChange(added.map((edge) => ({ type: "add" as const, item: edge as never })));
    handOverAlongEdges(added as never);
  };

  // #662: scenarios the apply saved join the canvas's, which a save writes;
  // one the canvas holds already takes the saved one's place. An Undo's
  // scenarios leave (*removed*), in the same write. Outcomes lists by id
  // (*outcomes*) each go to the canvas's scenario of that id, which keeps
  // the rest, a name given here that no save wrote yet among it: a list a
  // plan's step filled or cut, or the lists the Undo of a plan that changed
  // only such lists gives back. A change that saves none, takes none away and
  // gives no list leaves the canvas's scenarios unread, and a context that
  // holds none (a canvas whose operations are stood in for) reads as none.
  const joinSaved = (saved: Scenario[] | undefined, removed?: string[], outcomes?: Record<string, string[]>) => {
    const lists = new Map(Object.entries(outcomes ?? {}).filter(([, list]) => Array.isArray(list)));
    if (!saved?.length && !removed?.length && !lists.size) return;
    const held = scenarios ?? [];
    const gone = new Set(removed ?? []);
    if (!saved?.length && !held.some((s) => gone.has(s.id) || lists.has(s.id))) return;
    setScenarios(
      joinScenarios(held, saved ?? [])
        .filter((s) => !gone.has(s.id))
        .map((s) => (lists.has(s.id) ? { ...s, outcomes: [...lists.get(s.id)!] } : s)),
    );
  };

  // The goal the plan gave a dataflow that had none, or the one its Undo put
  // back, which the Goal line shows and a save writes. It lands only on the
  // goal the server's step found, read as the canvas holds it now: the plan's
  // on a goal still empty or only whitespace, the Undo's (which names the
  // plan's goal, `goalSet`) on a goal that still reads the plan's. A goal the
  // person set here meanwhile, while the room's socket was down, stays.
  const takeGoal = (task: string | undefined, goalSet: string | undefined) => {
    if (typeof task !== "string") return;
    const goal = workflowGoalRef?.current ?? workflowGoal ?? "";
    if (typeof goalSet === "string" ? goal === goalSet : !goal.trim()) setWorkflowGoal(task);
  };

  // What a landed plan removes, or an Undo takes away (dev/62): the plan's
  // card names every victim, and the edge cascade travels in the same event,
  // so victims and their edges leave in one operation with manual-delete
  // bookkeeping, without the manual "remove the edges first" guard (which
  // reads the not-yet-committed edge state and would refuse every connected
  // victim). Already-absent elements (user deleted them live) are a no-op.
  const removeReviewed = (live: Set<string>, nodeIds: string[] | undefined, edgeIds: string[] | undefined) => {
    const removedNodeIds = (nodeIds ?? []).filter((id) => live.has(id));
    const removedEdgeIds = edgeIds ?? [];
    if (removedNodeIds.length || removedEdgeIds.length) {
      applyReviewedRemovals(removedNodeIds, removedEdgeIds);
    }
  };

  // The dashboard's tiles on a canvas no doc binds: each tile's place and
  // size into its node's data, a field the Undo took out taken out here too,
  // then its pin as the pin in its header takes it, which records the outputs
  // the tiles read, on the owner's canvas alone (`setPinForDashboard`).
  const placeTiles = (tiles: AgentDashboardTile[]) => {
    const live = new Map(getNodes().map((n) => [n.id, n]));
    let placed = false;
    for (const tile of tiles) {
      const node = live.get(tile.id);
      if (!node) continue;
      const fields = TILE_PLACE_FIELDS.filter((field) => field in tile);
      if (fields.length > 0) {
        const data: Record<string, unknown> = { ...node.data };
        for (const field of fields) {
          const value = tile[field];
          if (typeof value === "number") data[field] = value;
          else delete data[field];
        }
        updateDataNode(tile.id, data);
        placed = true;
      }
      if ("dashboardPinned" in tile) setPinForDashboard(tile.id, tile.dashboardPinned === true);
    }
    if (placed) markDirty();
  };

  // The tab that asked for a change of the dashboard's pins, on a canvas the
  // doc binds: once its nodes show the pins, which the doc brings in its own
  // time, it records the outputs the tiles read, as a pin does.
  const recordOncePinsShow = (tiles: AgentDashboardTile[]) => {
    const pins = tiles.filter((tile) => "dashboardPinned" in tile);
    if (pins.length === 0 || !recordOutputsSoon) return;
    let looks = 0;
    const look = () => {
      const live = new Map(reactFlow.getNodes().map((n) => [n.id, n]));
      const shown = pins.every((tile) => {
        const node = live.get(tile.id);
        return !node || Boolean(node.data?.dashboardPinned) === (tile.dashboardPinned === true);
      });
      looks += 1;
      if (shown || looks >= PINS_SHOWN_LOOKS) recordOutputsSoon();
      else window.setTimeout(look, PINS_SHOWN_POLL_MS);
    };
    look();
  };

  // An agent's selection in a view, or its Undo: every tab's view takes the
  // entry from the dataflow's doc (`node.data.sharedSelections`), which the
  // mutation does not carry. Only the tab that asked for it, or pressed its
  // Undo, writes the view's tags, once its view shows what the doc holds
  // after it (`writeAgentSelectionTags`); no tab writes them from the entry.
  const tagsOfAgentSelection = (mutation: Extract<AgentCanvasMutation, { kind: "node-selection-applied" }>) => {
    if (!mutation.byThisTab) return;
    writeAgentSelectionTags?.(mutation.nodeId, mutation.view, mutation.changeId, mutation.undone === true);
  };

  // An agent's change (or its Undo) the server wrote into the dataflow's doc,
  // on a canvas the doc binds: the doc brings it, under the agent's name, so
  // writing it here too would write it again, as this tab's person. Only what
  // the doc does not carry is this tab's: the entry of a node's code in its
  // history (`applyNodeContent` files only that when bound), the view, and,
  // in the tab that asked for it or clicked its Undo (`byThisTab`), the
  // automatic run new widget values ask for, as a value set in this tab asks
  // for it, the record of the outputs the dashboard's tiles read, after a
  // change of its pins, and the tags of a view an agent selected in. The doc
  // leaves the node out of date in every tab; only the asking tab runs it,
  // once.
  const landedThroughTheDoc = (mutation: AgentCanvasMutation) => {
    if (mutation.kind === "node-selection-applied") {
      tagsOfAgentSelection(mutation);
    } else if (mutation.kind === "node-content-applied") {
      if (mutation.agent) applyNodeContent(mutation.nodeId, mutation.content, mutation.agent);
      else applyNodeContent(mutation.nodeId, mutation.content);
    } else if (mutation.kind === "node-settings-applied" && mutation.byThisTab) {
      const node = getNodes().find((n) => n.id === mutation.nodeId);
      if (node && settingsChangeOutput(node.data?.nodeType, mutation.settings)) requestAutoRun([mutation.nodeId]);
    } else if (mutation.kind === "graph-created" && !processedRef.current.has(mutation.planId)) {
      processedRef.current.add(mutation.planId);
      window.setTimeout(() => fitViewWithMenuOffset(reactFlow, { duration: 400 }), 50);
    } else if (mutation.kind === "dashboard-pins-applied" && mutation.byThisTab) {
      recordOncePinsShow(mutation.tiles);
    }
  };

  handlerRef.current = (mutation: AgentCanvasMutation) => {
    if (mutation.landed && dataflowDoc?.bound()) {
      landedThroughTheDoc(mutation);
      return;
    }
    if (mutation.kind === "node-content-applied") {
      // The agent that wrote it, which the node's change is named after.
      if (mutation.agent) applyNodeContent(mutation.nodeId, mutation.content, mutation.agent);
      else applyNodeContent(mutation.nodeId, mutation.content);
      return;
    }
    if (mutation.kind === "node-settings-applied") {
      applyNodeSettings(mutation.nodeId, mutation.settings);
      return;
    }
    if (mutation.kind === "node-save-output-applied") {
      const saved = getNodes().find((n) => n.id === mutation.nodeId);
      if (!saved) return;
      updateDataNode(saved.id, { ...saved.data, saveOutputDataset: mutation.saveOutputDataset });
      markDirty();
      return;
    }
    if (mutation.kind === "dashboard-pins-applied") {
      placeTiles(mutation.tiles);
      return;
    }
    if (mutation.kind === "node-selection-applied") {
      tagsOfAgentSelection(mutation);
      return;
    }
    if (mutation.kind === "plan-removals") {
      // A node an agent added, undone: it leaves with its connections. A
      // scenario it copied leaves with its nodes. Nothing to insert, no fit.
      const key = `removals:${mutation.planId}`;
      if (processedRef.current.has(key)) return;
      processedRef.current.add(key);
      removeReviewed(new Set(getNodes().map((n) => n.id)), mutation.removedNodeIds, mutation.removedEdgeIds);
      joinSaved(undefined, mutation.removedScenarioIds);
      return;
    }
    if (mutation.kind === "graph-created") {
      // dev/52: a whole applied plan — bulk nodes + edges through the same
      // provider paths a manual build uses, then a fit (a plan deserves a
      // framing, not a center). Idempotent per plan id, or per step of it:
      // a canvas no doc binds takes a plan a step at a time, each step
      // framed as it lands.
      const key = typeof mutation.step === "number" ? `${mutation.planId}:${mutation.step}` : mutation.planId;
      if (processedRef.current.has(key)) return;
      processedRef.current.add(key);
      const live = new Set(getNodes().map((n) => n.id));
      // Removals FIRST (dev/59), through the reviewed path.
      removeReviewed(live, mutation.removedNodeIds, mutation.removedEdgeIds);
      for (const node of mutation.nodes) {
        if (!live.has(node.id)) insertNode(node);
      }
      insertEdges(mutation.edges);
      // A node on the canvas the plan took into a scenario's box moves to its
      // place there, and its Undo moves it back, as a drag moves one.
      const moved = (mutation.movedNodes ?? []).filter((m) => live.has(m.id));
      if (moved.length) {
        onNodesChange(moved.map((m) => ({ type: "position" as const, id: m.id, position: { x: m.x, y: m.y } })));
      }
      joinSaved(mutation.scenarios, mutation.removedScenarioIds, mutation.scenarioOutcomes);
      takeGoal(mutation.task, mutation.goalSet);
      window.setTimeout(
        () => fitViewWithMenuOffset(reactFlow, { duration: 400 }),
        50,
      );
      return;
    }
    if (mutation.kind === "package-nodes-created") {
      // dev/89: an applied package draft. Registry-BEFORE-canvas: the new
      // package's descriptors must resolve before UniversalNode paints its
      // nodes — store entry first (deduped), then the registry pulse, then
      // the inserts. Idempotent per artifact digest.
      if (processedRef.current.has(mutation.artifactDigest)) return;
      processedRef.current.add(mutation.artifactDigest);
      // The store holds a ReadonlySet (dev/90 A11: `.includes` here threw at
      // the live Apply — Sets have `.has`; spread covers both shapes).
      const current = getCurrentProjectPackages();
      if (!current?.has(mutation.packageDir)) {
        setCurrentProjectPackages([...(current ?? []), mutation.packageDir]);
      }
      void refreshPackageRegistry().then(() => {
        const live = new Set(getNodes().map((n) => n.id));
        const fresh = mutation.nodes.filter((n) => !live.has(n.id));
        for (const node of fresh) insertNode(node);
        const first = fresh[0] ?? mutation.nodes[0];
        if (first && !reveal([first.id])) {
          setCenter(first.x + NODE_CENTER_X, first.y + NODE_CENTER_Y, {
            zoom: getZoom(),
            duration: CENTER_ANIMATION_MS,
          });
        }
      });
      return;
    }
    const { node } = mutation;
    if (processedRef.current.has(node.id)) return; // re-fired event: no-op
    if (getNodes().some((n) => n.id === node.id)) return; // already live: no-op
    processedRef.current.add(node.id);
    insertNode(node);
    if (mutation.edges?.length) insertEdges(mutation.edges);
    // The backend placement is right of the whole graph extent: bring the
    // node into view so "created" is visible, not off-screen (dev/51). In the
    // notebook view that is its cell, scrolled into view.
    if (!reveal([node.id])) {
      setCenter(node.x + NODE_CENTER_X, node.y + NODE_CENTER_Y, {
        zoom: getZoom(),
        duration: CENTER_ANIMATION_MS,
      });
    }
  };

  useEffect(
    () => subscribeAgentCanvasMutations((m) => handlerRef.current(m)),
    [],
  );
}
