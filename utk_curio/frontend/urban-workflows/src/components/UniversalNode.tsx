import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import CSS from "csstype";
import { useEdges, useUpdateNodeInternals } from 'reactflow';
import { useNotebookViewContext } from '../providers/flow/notebookViewContext';
import { notebookCellBox, notebookOutputBox } from '../utils/notebookLayout';
import { withInputCircles } from '../adapters/node/handleHelpers';
import { growsInputCircles, inputCapacity, wiredInputSlots } from '../utils/inputSlots';
import { NodeContainer } from './styles';
import NodeEditor from './editing/NodeEditor';
import DescriptionModal from './DescriptionModal';
import { OutputIcon } from './edges/OutputIcon';
import { InputIcon } from './edges/InputIcon';
import { getNodeDescriptor, tryGetNodeDescriptor, subscribeToRegistry } from '../registry/nodeRegistry';
import { isRegistryReady, subscribeToRegistryReady } from '../registry/registryReadiness';
import { isAutarkNodeType, storedResultOnly } from '../registry/declaredNodes';
import { isVegaLiteNodeType } from '../registry/vegaLiteNodes';
import { UnresolvedNode, unresolvedNodeMessage } from './UnresolvedNode';
import { NodeHandles } from './nodes/NodeHandles';
import { behaviorDataView } from "../utils/behaviorDataView";
import { echoedCircles } from "../utils/selectionEcho";
import { bringsNothingNew, isRestoredInput } from "../utils/restoredInput";
import { detectWebGpuSupport } from "../utils/webgpuSupport";
import { readCanvasTemplateConfig, resolveEditorTabFlags } from '../utils/canvasTemplateConfig';
import { useNodeState, type NodeOutput } from '../hook/useNodeState';
import { classifyAutkSpecString } from '../utils/autkSpecKind';
import { NODE_CATEGORY_KEY } from '../constants/nodeCategoryPalette';
import { packageNeededOutput } from '../utils/executionResult';
import { unversionedNodeType } from '../utils/flowNodeCanonicalType';
import { hasIncomingEdge, upstreamErroredMessage } from '../utils/nodeEmptyState';
import { NEEDS_PACKAGE, NOT_RUN } from '../utils/nodeRunStatus';
import { isEmptySpecBuffer } from '../utils/starterSpec';
import { OUT_OF_DATE } from '../utils/references/runKeys';
import { restoredLine } from '../utils/restoredOutputs';
import { widgetValuesKey } from '../utils/widgets/dashboardControls';
import {
  DASHBOARD_TILE_DEFAULT_HEIGHT,
  DASHBOARD_TILE_DEFAULT_WIDTH,
} from '../utils/dashboardLayout';
import { NodeBehaviorHook, TIconCardinality } from '../registry/types';
import type { ICodeData } from '../types/nodeTypes';
import { useFlowContext } from '../providers/FlowProvider';
import { NodeAgentBadges } from './agents/attach/NodeAgentBadges';
import { useHostedGuest } from './apiSettings/useHostedGuest';
import { NeededPackage } from './editing/MissingModuleNotice';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import { useCollab } from '../providers/CollaborationProvider';
import { agentChipVerb, agentHolding, agentWithAsker, canvasRole, isOwnParticipant, surelyWatches } from '../providers/collab/participants';
import { useAgentHold } from '../providers/collab/agentHolds';
import { lettersOf } from '../providers/collab/people';
import { numberedName } from '../providers/collab/presence';
import { agentCategoryIcon, agentCategoryKey } from './menus/nodes/agentsPalette/agentCategoryStyle';
import badgeStyles from './agents/attach/AgentAvatarBadge.module.css';
import ErrorBoundary from "./ErrorBoundary";
import { NodeOutcomeStrip } from './nodes/NodeOutcomeStrip';

// The body calls its descriptor's `useNodeBehavior`. Calling a *different* hook
// at the same call site violates React's rules of hooks and corrupts the state
// slots ("baseQueue is undefined", "Should have a queue"). The hook changes when
// `data.nodeType` does (Save-As rebinds the node to a new package kind), and it
// can change while the type stays. A full load, by a dataflow's link or a
// reload, builds the descriptors before the bundle of a package that ships its
// own behavior has run, so a node of that package (one made with
// `scripts/new_package.py --with-ui`) mounts with the generic package hook, and the rebuild
// that follows the bundle's registration hands the same type the package's
// hook. Keying the inner body by its type and by the hook it calls
// (`behaviorHookId`) remounts it in both cases, so the new hook chain starts
// fresh. A rebuild that keeps the hook keeps the body and what it holds.
//
// The outer wrapper also gates on descriptor presence: a node imported from a
// saved dataflow can mount before its package's descriptor has finished
// registering (race against `refreshPackageRegistry` mid-`loadProject`). We
// render a placeholder until the registry catches up — `useSyncExternalStore`
// subscribes to registry mutations so the body remounts as soon as its
// descriptor lands.
//
// That wait is only right while the registry might still deliver. Once it has
// settled, a missing descriptor means no installed package provides this type,
// and continuing to say "Loading node…" is a lie the user cannot see past —
// which is exactly what the street-vision example showed, permanently (#233).
// `UnresolvedNode` tells the two apart, and renders handles either way so the
// edges touching it can still be drawn.
//
// A run triggers such a node as it triggers any other, and waits for it to
// report. It cannot run, so `UnresolvedRunAnswer` reports at once that its run
// failed, naming its type as its card does: the run moves on and skips what it
// feeds, rather than waiting for it until the stall watchdog gives up.
const UniversalNode = React.memo(function UniversalNode({ data, isConnectable }: { data: any; isConnectable: boolean }) {
  // The snapshot must be stable when the descriptor exists so React doesn't
  // tear-and-rebuild on every keystroke; return the descriptor itself (or
  // null) and re-subscribe on every registry pulse.
  const descriptor = useSyncExternalStore(
    subscribeToRegistry,
    () => tryGetNodeDescriptor(data.nodeType) ?? null,
  );
  const registryReady = useSyncExternalStore(
    subscribeToRegistryReady,
    isRegistryReady,
    () => false,
  );
  if (!descriptor) {
    return (
      <>
        <UnresolvedRunAnswer
          nodeId={data.nodeId}
          nodeType={data.nodeType}
          triggerExec={data.triggerExec}
          registryReady={registryReady}
        />
        <UnresolvedNode
          nodeId={data.nodeId}
          nodeType={data.nodeType}
          registryReady={registryReady}
        />
      </>
    );
  }
  const bodyKey = `${data.nodeType}#${behaviorHookId(descriptor.adapter.useNodeBehavior)}`;
  return <UniversalNodeBody key={bodyKey} data={data} isConnectable={isConnectable} />;
});

// A number for each behavior hook a node's body has called, so the body's key
// can name its hook. Weak, so a hook nothing holds any more can go.
const behaviorHookIds = new WeakMap<NodeBehaviorHook, number>();
let lastBehaviorHookId = 0;

/** The number of *hook*: the same hook always gets the same number. */
function behaviorHookId(hook: NodeBehaviorHook): number {
  let id = behaviorHookIds.get(hook);
  if (id === undefined) {
    lastBehaviorHookId += 1;
    id = lastBehaviorHookId;
    behaviorHookIds.set(hook, id);
  }
  return id;
}

/**
 * What a node with no descriptor answers a run that triggers it: a failed run,
 * with its card's title as the message. A trigger that comes while the registry
 * may still deliver the descriptor is answered once the registry has settled
 * without it; if the descriptor comes, the node's body mounts instead. As the
 * body does, it answers no trigger from before it mounted.
 */
function UnresolvedRunAnswer({ nodeId, nodeType, triggerExec, registryReady }: {
  nodeId: string;
  nodeType: string;
  triggerExec?: number;
  registryReady: boolean;
}) {
  const { signalNodeExecDone } = useFlowContext();
  const answeredRef = useRef<number>(triggerExec ?? 0);
  useEffect(() => {
    const current = triggerExec ?? 0;
    if (!registryReady || current <= answeredRef.current) return;
    answeredRef.current = current;
    signalNodeExecDone(nodeId, { failed: true, message: unresolvedNodeMessage(nodeType) });
  }, [triggerExec, registryReady]);
  return null;
}

/**
 * A node's body, *children*, and its error line, *outcome*. With *under*, the
 * line goes under the body, which gets shorter by it; without, it places
 * itself over the body's bottom. In a notebook cell, which is as tall as its
 * content, and on a dashboard, which shows no line, the two boxes lay nothing
 * out (*laidOut* false). They stay, so a switch of view keeps the body mounted.
 */
function BodyWithOutcome({ under, laidOut, outcome, children }: {
  under: boolean;
  laidOut: boolean;
  outcome: React.ReactNode;
  children: React.ReactNode;
}) {
  if (!under) return <>{children}{outcome}</>;
  return (
    <div style={laidOut ? { display: "flex", flexDirection: "column", height: "100%" } : { display: "contents" }}>
      <div style={laidOut ? { flex: 1, minHeight: 0 } : { display: "contents" }}>{children}</div>
      {outcome}
    </div>
  );
}

const UniversalNodeBody = React.memo(function UniversalNodeBody({ data, isConnectable }: { data: any; isConnectable: boolean }) {
  const descriptor = getNodeDescriptor(data.nodeType);
  const { adapter } = descriptor;

  const nodeState = useNodeState(data, descriptor.id);
  // dev/90 A15: behaviors read content as data.code OR data.content — hand
  // the hook the compat view (render-time only, never persisted).
  const behavior = adapter.useNodeBehavior(behaviorDataView(data), nodeState);
  const edges = useEdges();

  // A template with one input port that takes several edges grows a circle
  // per edge (utils/inputSlots). React Flow is told when the circles change,
  // or an edge to a new circle would have nothing to attach to.
  const growsCircles = !behavior.handlesOverride && growsInputCircles(descriptor.inputPorts);
  const wiredSlots = growsCircles ? wiredInputSlots(edges, data.nodeId) : [];
  const baseHandles = growsCircles
    ? withInputCircles(adapter.handles, wiredSlots, inputCapacity(descriptor.inputPorts))
    : adapter.handles;
  const circleIds = baseHandles.map((h) => h.id).join(",");
  const updateNodeInternals = useUpdateNodeInternals();
  useEffect(() => {
    if (growsCircles) updateNodeInternals(data.nodeId);
  }, [circleIds]);
  // The handles a behavior adds, as an Autark node of several views adds a dot
  // per view: React Flow is told when they change, so an edge to a dot that
  // came with a new view has a handle to attach to. Those the node mounts with
  // React Flow measures itself.
  const dynamicIds = (behavior.dynamicHandles ?? []).map((h) => h.id).join(",");
  const measuredDynamicIdsRef = useRef(dynamicIds);
  useEffect(() => {
    if (measuredDynamicIdsRef.current === dynamicIds) return;
    measuredDynamicIdsRef.current = dynamicIds;
    updateNodeInternals(data.nodeId);
  }, [dynamicIds]);

  const sendCode = behavior.sendCodeOverride ?? nodeState.sendCode;
  const setSendCodeCallback = behavior.setSendCodeCallbackOverride ?? nodeState.setSendCodeCallback;
  const setOutputCallback = behavior.setOutputCallbackOverride ?? nodeState.setOutput;
  // What a node that owns the output it shows (a Data Pool) shows over it once
  // a run left the node out for a package, until it has another output.
  const [leftOut, setLeftOut] = useState<{ over: ICodeData; output: ICodeData } | null>(null);
  const output = leftOut && leftOut.over === behavior.outputOverride
    ? leftOut.output
    : behavior.outputOverride ?? nodeState.output;
  const showLoading = behavior.showLoading ?? false;
  const playDisabledByTemplate = behavior.disablePlay ?? adapter.container.disablePlay ?? false;

  const {
    signalNodeExecDone, dashboardOn, dashboardStopped, dashboardDrawn, projectId, edges: flowEdges, isRunActive, serverRunActive,
    nodes: flowNodes, viewerMode, ownedByCurio, markNodeExecuted, markNodeStale,
  } = useFlowContext();
  // In the notebook view the node is a cell: the page's width and as tall as
  // its content, its dots on the right edge where the bar draws its
  // connections, no cardinality markers.
  const notebook = useNotebookViewContext();
  const notebookOn = notebook.on && !dashboardOn;
  const kindConfig = readCanvasTemplateConfig({ data });
  const editorTabs = resolveEditorTabFlags(descriptor, kindConfig);
  const collab = useCollab();
  const hostedGuest = useHostedGuest();
  // On a watcher's canvas, the code of a node of a package only the dataflow's
  // owner has never runs: its Play shows its stored result, or which package
  // it needs. The server is asked nothing of one that a backend of the
  // package's own runs, whose results are not stored, or that an interface of
  // its own draws, which did not come here (`asksNothing`). The page alone
  // says what that one needs, so it has a Play only once the tab is known to
  // watch: till then the tab may be an invited editor's. A spec or controls
  // that only such an interface reads have no Play at all.
  const resultOnly = storedResultOnly(data.nodeType, canvasRole(viewerMode, collab));
  const specOnly = !!adapter.editor && !editorTabs.code && !descriptor.document;
  const asksNothing = resultOnly && (!!descriptor.backendHandler || !adapter.editor || specOnly);
  const disablePlay = playDisabledByTemplate
    || (asksNothing && (specOnly || !surelyWatches(viewerMode, collab, ownedByCurio)));
  const lastTriggerExecRef = useRef<number>(data.triggerExec ?? 0);
  // What the node showed before a run left it out, until a run reaches it.
  const beforeLeftOutRef = useRef<NodeOutput | null>(null);
  // The input this node's content was last compiled against, by a run or by the
  // restore path below, so neither repeats the other's work.
  const lastRenderedInputRef = useRef<unknown>(undefined);
  // The input that reached this node while its spec buffer was still empty, so
  // the restore path can tell an authoring gesture from a reload. See below.
  const starterFillInputRef = useRef<unknown>(undefined);
  const outputCodeRef = useRef(output?.code);
  // On a dashboard, the values of the node's own widgets, which a viewer
  // changes on its tile (#1117), and those it last drew with: a chart or a map
  // draws again with new ones (below). Every draw records them, and counts
  // itself (`drawSeqRef`), so an Autark draw still waiting for WebGPU knows a
  // later one took its place.
  const widgetValues = dashboardOn ? widgetValuesKey(data.widgets) : "";
  const drawnValuesRef = useRef(widgetValues);
  const drawSeqRef = useRef(0);

  // Lock-on-focus / unlock-on-blur. Safe to call always: useCollab()
  // returns no-op handlers off the canvas, and the room refuses a watcher's.
  const handleNodeFocus = () => {
    collab.lockNode(data.nodeId);
  };
  const handleNodeBlur = (e: React.FocusEvent<HTMLDivElement>) => {
    // Only release when focus leaves the entire node subtree — clicks
    // between buttons / handles inside the node shouldn't toggle the lock.
    if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
    collab.unlockNode(data.nodeId);
  };

  // Peer lock detection: the chip that says someone else is in this node.
  // This tab's own lock is suppressed so the user sees no chip over their own
  // node. Told apart by participant: another tab of the same account, or
  // another guest, holds a lock of its own. It never stops anyone typing:
  // code is typed together.
  const lockInfo = collab.lockedNodes?.[data.nodeId];
  const lockedByOther = Boolean(lockInfo && !isOwnParticipant(collab.participantId, lockInfo));
  // An agent's lock names the agent and who asked it, and its chip holds the
  // agent's glyph in its category's tint, as the agent's badge does; a
  // person's holds the letters their chip in the dock has.
  const lockingAgent = lockedByOther ? agentHolding(lockInfo) : null;
  // An agent selecting in one of the node's views takes no lock, as a click
  // takes none: its awareness alone names the node, and its chip shows in
  // every tab, the asker's too, as the lock of an agent that writes it does.
  const agentHold = useAgentHold(data.nodeId);
  const selectingAgent = !lockedByOther && agentHold?.writes === "selection" ? agentHold : null;
  const chipAgent = lockingAgent ?? selectingAgent;
  const lockingTint = chipAgent ? agentCategoryKey(chipAgent.category) : null;
  // A person goes by the name and the letters the dock gives them, a tab of
  // the shared guest account by its number: "Ana Owner", AO; "Shared Guest 2", G2.
  const lockingName = numberedName(lockInfo?.name || lockInfo?.username || "Someone", lockInfo);
  const lockingLetters = lettersOf(lockingName, lockInfo);

  useEffect(() => {
    const current = data.triggerExec ?? 0;
    if (current <= lastTriggerExecRef.current) return;
    lastTriggerExecRef.current = current;
    const before = beforeLeftOutRef.current;
    beforeLeftOutRef.current = null;
    // The server is asked nothing of the node: it goes back to the result the
    // dataflow opened with, whatever a run that left it out had it say, and
    // the run goes past it. With no result, one with a Play says which package
    // it needs, and one with none shows again what it did before.
    if (asksNothing && output?.code !== "success") {
      if (!data.opensWith && !disablePlay) {
        setOutputCallback(packageNeededOutput(descriptor.package!, hostedGuest));
        return;
      }
      const shown: NodeOutput | null = data.opensWith
        ? { code: "success", content: restoredLine(data.opensWith), runKey: data.executedCode }
        : before;
      if (shown) {
        setOutputCallback(shown);
        if (shown.code === "success" && shown.runKey !== OUT_OF_DATE) markNodeExecuted(data.nodeId);
        else markNodeStale(data.nodeId);
      }
    }
    if (asksNothing || disablePlay || !sendCode) {
      // A node with no Play that hands its input on once it has read it (a
      // Simple View) is done for the run once the rows have gone on.
      const handedOn = behavior.untilHandedOn;
      if (handedOn) void handedOn().then(() => signalNodeExecDone(data.nodeId));
      else signalNodeExecDone(data.nodeId);
      return;
    }
    setOutputCallback({ code: "exec", content: "" });
    sendCode(nodeState.code);
    lastRenderedInputRef.current = data.input;
    drawnValuesRef.current = widgetValues;
    drawSeqRef.current += 1;
  }, [data.triggerExec]);

  // A run that stopped above this node: a node feeding it failed, so the run
  // never triggered it (#603). It shows the reason as its outcome rather than
  // keeping the output of an earlier run as if it had just run. The Data Pool
  // owns the output it shows and says the same thing in its own empty state.
  // One left out since a node above it needs a package failed at nothing: it
  // was not run, and what it shows is out of date.
  const lastSkipExecRef = useRef<number>(data.skipExec ?? 0);
  useEffect(() => {
    const current = data.skipExec ?? 0;
    if (current <= lastSkipExecRef.current) return;
    lastSkipExecRef.current = current;
    beforeLeftOutRef.current ??= nodeState.output;
    if (data.skipNeedsPackage) {
      const notRun = { code: NOT_RUN, content: data.skipReason ?? "" };
      if (behavior.outputOverride) setLeftOut({ over: behavior.outputOverride, output: notRun });
      else nodeState.setOutput(notRun);
      markNodeStale(data.nodeId);
      return;
    }
    if (behavior.outputOverride) return;
    nodeState.setOutput({
      code: "error",
      content: data.skipReason || upstreamErroredMessage(),
    });
  }, [data.skipExec]);

  // A step of a run on the server (useServerRun): running, its outcome, or
  // stopped. Shown through the setter the node's own run uses, so the node
  // reads, reports and records it the same way. `onlyIfRunning` gives a played
  // node back its earlier output only if its own play showed nothing.
  const lastServerOutputRef = useRef<number>(data.serverOutput?.seq ?? 0);
  useEffect(() => {
    const next = data.serverOutput;
    if (!next || next.seq <= lastServerOutputRef.current) return;
    lastServerOutputRef.current = next.seq;
    if (next.onlyIfRunning && output?.code !== "exec") return;
    setOutputCallback(next.output);
  }, [data.serverOutput]);

  // ── Drawing from a restored input, with no Play ──────────────────────────
  //
  // A grammar node only draws when something calls its ``applyGrammar``, which
  // until now only a Play did. That is the whole reason a reloaded chart used to
  // be an empty box, and it is fatal on the dashboard, which has no play button
  // at all. Both kinds are compiled the same way a Play compiles them (through
  // ``sendCode``, so the widgets pass still resolves its markers first) rather
  // than by reaching into the behaviours.
  //
  // What is deliberately NOT here: code nodes. Their pane shows the run's stdout,
  // which no saved dataset can restore, so running one would execute the user's
  // code because they opened a page. A dashboard tile whose nodes have no saved
  // output gets one from a viewer's run on the server (useDashboardRun), not
  // from here.
  const kind = unversionedNodeType(String(data.nodeType ?? ""));
  const connected = hasIncomingEdge(flowEdges ?? edges, data.nodeId);
  const hasInput = data.input != null && data.input !== "";
  const specIsEmpty = isEmptySpecBuffer(nodeState.code);
  // The spec the node was written with: loaded, dropped or put in by an agent.
  // The buffer above can read empty for a moment when it is not (see below).
  const writtenSpecIsEmpty = isEmptySpecBuffer(data.defaultCode);
  // Vega compiles its spec against the rows its input names, so a restored input
  // is all it needs - on the canvas as much as on the dashboard. Keyed on the
  // input so a chart behind a Data Pool draws when the pool's fetch lands, and
  // guarded so the same input never recompiles twice.
  // Never while a run is in flight: the runner compiles this node itself, so
  // drawing it here too would draw it twice. (Two ``sendCode`` calls in one
  // tick run the node once, with the last code: NodeEditor counts them.)
  // Whatever a run leaves behind is what this draws from the next time an
  // input arrives. A run on the server counts too: its
  // browser part compiles the maps and charts it walks as Run All does, and a
  // chart it leaves out draws here once the run ends, from the input that
  // arrived during it.
  const runInFlight = !!isRunActive || !!serverRunActive;
  const runInFlightRef = useRef(runInFlight);
  runInFlightRef.current = runInFlight;
  // Why the dashboard's last run stopped short of the tiles, read when WebGPU
  // answers (below).
  const dashboardStoppedRef = useRef(dashboardStopped);
  dashboardStoppedRef.current = dashboardStopped;
  // The grammar nodes that draw from their input on their own, by one rule: a
  // Vega chart (a package's too, registry/vegaLiteNodes), and an Autark
  // document that renders (a map or a plot), in a package's Autark node too
  // (registry/declaredNodes). An Autark data or compute step stays on Play.
  const vegaChart = isVegaLiteNodeType(kind);
  const autarkNode = isAutarkNodeType(kind);
  const autarkRender = autarkNode && classifyAutkSpecString(nodeState.code) === "render";
  const drawsFromInput = vegaChart || autarkRender;
  // What a map draws first in a dataflow that opens with results: the file its
  // own stored result is in, "" for none. That draw is no run of it. Undefined
  // once the node ran, or any other does.
  const opensWithRef = useRef<string | undefined>(
    !dashboardOn && autarkRender && (data.opensWith ? output?.content === restoredLine(data.opensWith) : !output?.code)
      ? data.opensWith
      : undefined,
  );
  if (runInFlight) opensWithRef.current = undefined;
  // What lands while the node draws, a new input or a new value of its own
  // widgets, is drawn once that draw ends (below). What lands while that draw
  // still waits for the server to prepare a map's tiles (`waits`), which can
  // take minutes, is drawn at once: the newer document ends the older one's
  // wait (autkGrammarBehavior's `drawGrammar`).
  const drawing = output?.code === "exec" && !nodeState.output?.waits;
  const drawingRef = useRef(drawing);
  drawingRef.current = drawing;
  // A dashboard's tile that draws tells its page once it has drawn, or said
  // why it cannot, which of the outputs it read name a raster that is gone,
  // and null while it has yet to: the page has such a raster made again once
  // every tile has drawn (useDashboardRun). A chart, and a map nobody has
  // written, draw from an input alone. This effect comes before those that
  // draw, so a tile that ends one drawing and begins another has yet to.
  const tileDraws = !!dashboardOn && !!data.dashboardPinned && !disablePlay && (vegaChart || autarkNode)
    && (vegaChart || writtenSpecIsEmpty ? connected : classifyAutkSpecString(data.defaultCode) === "render");
  const hasBegunRef = useRef(false);
  useEffect(() => {
    if (!tileDraws) return;
    if (output?.code === "exec") hasBegunRef.current = true;
    const ended = hasBegunRef.current && (output?.code === "success" || output?.code === "error");
    dashboardDrawn?.(data.nodeId, ended ? nodeState.output?.gone ?? [] : null);
  }, [tileDraws, output]);
  /**
   * Draw the node as a Play does, from its input and its widgets' values as
   * they stand.
   *
   * An Autark map needs WebGPU. Without it, opening a project must not raise
   * one error per map: the node keeps its "not drawn yet" body, and a Play
   * shows the in-node explanation. The probe is async, so the run state is
   * read again once it answers. A dashboard's map has no Play for its
   * visitor: it runs anyway, and its body says why it cannot draw, with no
   * toast (autkGrammarBehavior). Not after a run stopped short of it: the
   * tile names the step that could not run instead (useDashboardRun).
   *
   * Only the newest draw asked for goes. A Data Pool hands its rows on with
   * every fetch that lands, so a second input can arrive while the probe is
   * out, and every node waits on the same probe; so can a viewer's new value
   * of the map's own widget. Drawing both would draw the map twice, the first
   * time from what is no longer its input.
   */
  const draw = () => {
    const seq = ++drawSeqRef.current;
    if (tileDraws) dashboardDrawn?.(data.nodeId, null);
    const code = nodeState.code;
    // The input and values a draw goes with count as drawn once it goes. One
    // the probe's answer turns back (a run started, or the node is drawing)
    // leaves them to the next draw, which the end of that run or draw asks for.
    const input = data.input;
    const values = widgetValues;
    const send = () => {
      const onlyShown = bringsNothingNew(input, lastRenderedInputRef.current);
      lastRenderedInputRef.current = input;
      drawnValuesRef.current = values;
      const opensWith = opensWithRef.current;
      opensWithRef.current = undefined;
      // Neither is a run of the node: the result it opens with, nor what brings nothing new.
      setOutputCallback({ code: "exec", content: "", ...(opensWith ? { opensWith } : onlyShown ? { onlyShown } : {}) });
      sendCode(code);
    };
    if (!autarkRender) {
      send();
      return;
    }
    void detectWebGpuSupport().then((support) => {
      if (!support.supported && !(dashboardOn && !dashboardStoppedRef.current)) return;
      if (drawSeqRef.current !== seq) return;
      if (runInFlightRef.current || drawingRef.current) return;
      send();
    });
  };
  useEffect(() => {
    if (!vegaChart && !autarkNode) return;
    // An input that lands while the buffer is still empty belongs to a node
    // somebody is wiring up right now: `vegaBehavior` fetches a preview and
    // fills the buffer with a spec guessed from that input's columns a moment
    // later. Drawing the guess would run the node on connect and pull its
    // editor to the output pane while the author is still typing into it, which
    // is not what a restore is for. A reload looks like this for a moment, so
    // the node's written spec decides, not the buffer: the editor mounts on
    // `{}` and floats it into the buffer until Monaco loads and applies the
    // saved spec, and a restored input lands in that window (#711). An input
    // a load brought to a node nobody has written finds nobody wiring either,
    // nor does one of a node that came back as it had drawn (useLeftNodes):
    // the starter chosen from it is drawn as a written spec is (below). Canvas
    // only: a pinned tile always opens with its spec already loaded, and the
    // dashboard has no author to interrupt.
    if (!dashboardOn && hasInput && specIsEmpty && writtenSpecIsEmpty) {
      starterFillInputRef.current = data.input;
    }
    // Recorded above for either grammar, even before an empty Autark editor can
    // say whether it renders: the starter it is about to receive does.
    if (!drawsFromInput) return;
    if (!sendCode || disablePlay || specIsEmpty) return;
    // Drawing: an input that lands meanwhile waits for that draw to end, which
    // runs this again and draws it.
    if (runInFlight || drawing) return;
    if (!hasInput) return;
    // A selection coming back through a Data Pool: the same rows with new
    // `interacted` flags, which useVega's hot reload sets on the rows the view
    // already holds, whichever of the node's inputs it comes back on. Rebuilding
    // the chart would throw its own selection away.
    if (echoedCircles(data.input, lastRenderedInputRef.current).length > 0) return;
    const cameBack = !!data.drewBefore && bringsNothingNew(data.input, undefined);
    const openedOnStarter = !!behavior.defaultValueIsStarter && (isRestoredInput(data.input) || cameBack);
    if (starterFillInputRef.current === data.input && !openedOnStarter) return;
    if (lastRenderedInputRef.current === data.input) return;
    draw();
  }, [vegaChart, autarkNode, drawsFromInput, autarkRender, sendCode, disablePlay, specIsEmpty, writtenSpecIsEmpty, behavior.defaultValueIsStarter, hasInput, data.input, runInFlight, drawing, dashboardOn]);

  // A wired Autark render tile draws by the rule above when its input lands. An
  // unwired one never receives an input, so it is drawn once here, on the
  // dashboard: its document loads everything it draws. Its upstream data and
  // compute nodes are not run - their layers come from the Data Catalog.
  const autoRenderedRef = useRef(false);
  const isPinnedAutarkTile =
    dashboardOn
    && !!data.dashboardPinned
    && autarkRender;
  useEffect(() => {
    if (!isPinnedAutarkTile || autoRenderedRef.current) return;
    if (!sendCode || disablePlay || specIsEmpty) return;
    if (runInFlight || output?.code === "exec") return;
    if (connected) return;
    autoRenderedRef.current = true;
    drawnValuesRef.current = widgetValues;
    drawSeqRef.current += 1;
    setOutputCallback({ code: "exec", content: "" });
    sendCode(nodeState.code);
  }, [isPinnedAutarkTile, sendCode, disablePlay, specIsEmpty, connected, hasInput, runInFlight]);

  // On a canvas, an unwired map is drawn by itself once as well, when its
  // dataflow opens with results: from its own, or with nothing to load.
  useEffect(() => {
    if (connected || !autarkRender || opensWithRef.current === undefined) return;
    if (!opensWithRef.current && !behavior.drawsAlone) return;
    if (!sendCode || disablePlay || specIsEmpty || runInFlight || drawing) return;
    draw();
  }, [connected, autarkRender, behavior.drawsAlone, sendCode, disablePlay, specIsEmpty, runInFlight, drawing]);

  // A tile's own widgets are a viewer's controls on a dashboard (#1117), and
  // the server never runs a pinned node: a new value draws the chart or map
  // again here, as a new input does, from its input or, for an unwired map,
  // from its document. After the two effects above, and every draw records
  // the values it drew with, so a render draws once. A value set while the
  // tile draws is drawn once that draw ends.
  useEffect(() => {
    if (!dashboardOn || !drawsFromInput) return;
    if (drawnValuesRef.current === widgetValues) return;
    if (!sendCode || disablePlay || specIsEmpty) return;
    if (runInFlight || drawing) return;
    if (!hasInput && !(autarkRender && !connected)) return;
    draw();
  }, [dashboardOn, drawsFromInput, widgetValues, sendCode, disablePlay, specIsEmpty, runInFlight, drawing, hasInput, autarkRender, connected]);

  useEffect(() => {
    outputCodeRef.current = output?.code;
    if (output?.code === "error" || output?.code === "success") {
      // A failure stops the run below this node (#603).
      signalNodeExecDone(data.nodeId, { failed: output.code === "error" });
    } else if (output?.code === NEEDS_PACKAGE) {
      // So does a package it needs, though nothing failed: the result it had
      // stays, out of date.
      markNodeStale(data.nodeId);
      signalNodeExecDone(data.nodeId, { needsPackage: true });
    }
    // Keyed on the OBJECT, not `output?.code`: a node that errors twice in a
    // row (e.g. a node re-triggered by Play with inputs still missing) keeps
    // code === "error", and a code-keyed effect never re-fires — the run then
    // hangs on the stall watchdog. setOutput always produces a fresh object,
    // and signalNodeExecDone ignores nodes outside the active level, so
    // duplicate signals are harmless (dev/64).
  }, [output]);

  // Signal done on unmount if the node was still executing (e.g. deleted while running).
  useEffect(() => {
    return () => {
      if (outputCodeRef.current === "exec") {
        signalNodeExecDone(data.nodeId);
      }
    };
  }, []);
  // Prefer data.defaultCode (always up-to-date via updateDefaultCode / setNodes) over
  // the locally-cached templateData.code which is only initialised once when templateId
  // first appears and never re-synced.  This ensures that programmatic code updates
  // (e.g. dataset drag-and-drop, AI suggestions) are reflected in the Monaco editor.
  const defaultValue =
    behavior.defaultValueOverride ??
    data.defaultCode ??
    nodeState.templateData.code;
  // A starter the node chose here is shown, and is not its code until edited.
  const starter = behavior.defaultValueIsStarter ? behavior.defaultValueOverride : undefined;
  // Told to what reads the node's data, as its code is (`nobodyHasWritten`).
  useEffect(() => {
    data.starter = starter;
  }, [data, starter]);
  const readOnly =
    nodeState.templateData.custom != undefined && nodeState.templateData.custom === false;

  const allHandles = behavior.handlesOverride
    ?? [...baseHandles, ...(behavior.dynamicHandles ?? [])];
  // Nothing lies over an Autark map: the node's error line goes under it.
  const outcomeUnderBody = autarkNode;

  return (
    // ``display: contents`` keeps the wrapper invisible to ReactFlow's
    // layout (handle positioning relies on ``.react-flow__node`` as the
    // anchor) while still catching React's bubbled focus/blur events.
    <div
      onFocus={handleNodeFocus}
      onBlur={handleNodeBlur}
      style={{ display: "contents" }}
    >
      {(lockedByOther || chipAgent) && (
        // It takes the pointer, so its tooltip shows on hover. An agent's
        // says what it does there: "Selecting: View Analyst (asked by Ana)".
        <div
          className={lockingTint ? `collab-lock-chip ${badgeStyles[`tint_${lockingTint}` as keyof typeof badgeStyles]}` : "collab-lock-chip"}
          data-tooltip={chipAgent
            ? `${agentChipVerb(chipAgent.writes)}: ${agentWithAsker(chipAgent)}`
            : `Editing: ${lockingName}`}
          data-lock-agent={lockingTint ?? undefined}
          style={{
            position: "absolute",
            top: -8,
            right: -8,
            zIndex: 10,
            ...(chipAgent
              ? { background: "var(--curio-card-bg)", border: "1px solid rgba(0, 0, 0, 0.12)", boxSizing: "border-box" as const }
              : { background: "#ff9800", color: "#fff" }),
            borderRadius: "50%",
            width: 22,
            height: 22,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 10,
            fontWeight: 700,
            boxShadow: "0 1px 3px rgba(0,0,0,0.35)",
          }}
        >
          {chipAgent ? (
            <FontAwesomeIcon icon={agentCategoryIcon(chipAgent.category)} aria-hidden="true" />
          ) : (
            lockingLetters
          )}
        </div>
      )}
      {!dashboardOn && (
        <NodeHandles
          nodeId={data.nodeId}
          data={data}
          handles={allHandles}
          isConnectable={isConnectable}
          notebookOn={notebookOn}
          edges={edges}
          nodes={flowNodes}
        />
      )}

      <NodeContainer
        nodeId={data.nodeId}
        data={data}
        handleType={adapter.container.handleType}
        isLoading={showLoading}
        // An Autark node that only loads or computes shows text.
        drawsPicture={NODE_CATEGORY_KEY[descriptor.category] === "vis" && (!autarkNode || autarkRender)}
        noContent={adapter.container.noContent}
        // A tile keeps its own size, which the dashboard's resize handle writes
        // to ``dashboardWidth``/``dashboardHeight``. Read only here: writing the
        // canvas fields from the dashboard would persist tile geometry as the
        // node's size on the canvas (TrillGenerator saves those).
        //
        // An unsized tile falls back to the dashboard's own default rather than
        // to the node's canvas size. A node is sized to sit among many on a
        // canvas, and at that size a tile reads as a stray node rather than as
        // the content of the page. The page fits every tile to the window, so
        // the larger default costs nothing when several are pinned.
        nodeWidth={
          dashboardOn
            ? (data.dashboardWidth ?? DASHBOARD_TILE_DEFAULT_WIDTH)
            : (data.nodeWidth ?? adapter.container.nodeWidth)
        }
        nodeHeight={
          dashboardOn
            ? (data.dashboardHeight ?? DASHBOARD_TILE_DEFAULT_HEIGHT)
            : (data.nodeHeight ?? adapter.container.nodeHeight)
        }
        // A notebook cell has the page's width and its content's height, at
        // least enough for its dots, passed on its own: the node's size props
        // stay its canvas size, so the node keeps that size when the canvas
        // comes back, and like a tile a cell never writes its size into the node.
        cellBox={notebookOn ? notebookCellBox(allHandles, notebook.cellWidth) : undefined}
        styles={adapter.container.styles as CSS.Properties<0 | (string & {}), string & {}> | undefined}
        disablePlay={disablePlay}
        storedResultOnly={resultOnly}
        output={output}
        code={nodeState.code}
        user={nodeState.user}
        sendCodeToWidgets={sendCode}
        setOutputCallback={setOutputCallback}
        promptDescription={nodeState.promptDescription}
      >
        {!dashboardOn && !notebookOn && adapter.inputIconType && <InputIcon type={adapter.inputIconType as TIconCardinality} />}

        <DescriptionModal
          nodeId={data.nodeId}
          nodeType={descriptor.id}
          name={nodeState.templateData.name}
          description={nodeState.templateData.description}
          accessLevel={nodeState.templateData.accessLevel}
          show={nodeState.showDescriptionModal}
          handleClose={nodeState.closeDescription}
          custom={nodeState.templateData.custom}
        />

        <BodyWithOutcome
          under={outcomeUnderBody}
          laidOut={!dashboardOn && !notebookOn}
          // dev/138: the node carries its own reason. A toast fades and a code
          // node's traceback lives in its output area, but a grammar or
          // presentation node had no surface at all, so a failed render was a
          // red word with no text. Outside the boundary on purpose: a node whose
          // content subtree crashed is exactly the one that must still say why.
          outcome={!dashboardOn && (
            <NodeOutcomeStrip
              nodeId={data.nodeId}
              projectId={projectId}
              output={output}
              inCell={notebookOn}
              underBody={outcomeUnderBody && !notebookOn}
            />
          )}
        >
        {/* Per-node blast radius (#201). A throw from one node's content used
            to unmount the whole React root - canvas, menus and every other
            node - leaving a blank page. Contained here, the rest of the
            dataflow keeps working and the broken node says so in place. */}
        <ErrorBoundary
          label={`node ${data.nodeId}`}
          // A render throw mid-run used to leave this node at "exec" for good:
          // the boundary swallows the subtree but UniversalNode stays mounted,
          // so neither the output watcher nor the unmount safety net fires and
          // the run is held until its ten-minute watchdog (#271).
          onError={(err) => setOutputCallback({ code: "error", content: err.message || "This node could not render." })}
        >
        {adapter.editor ? (
          <NodeEditor
            outputId={behavior.outputIdOverride ?? adapter.editor.outputId?.(data.nodeId)}
            setSendCodeCallback={setSendCodeCallback}
            code={editorTabs.code}
            grammar={editorTabs.grammar}
            widgets={editorTabs.widgets}
            provenance={editorTabs.provenance}
            disableWidgets={adapter.editor.disableWidgets}
            setOutputCallback={setOutputCallback}
            data={data}
            output={output}
            nodeType={descriptor.id}
            applyGrammar={behavior.applyGrammar}
            customWidgetsCallback={behavior.customWidgetsCallback}
            defaultValue={defaultValue}
            starter={starter}
            choosingStarter={behavior.choosingStarter}
            editorText={nodeState.code}
            readOnly={readOnly}
            floatCode={nodeState.setCode}
            contentComponent={behavior.contentComponent}
            viewRows={behavior.viewRows}
            controlsComponent={behavior.controlsComponent}
            ownWidgets={behavior.ownWidgets}
          />
        ) : (
          // ``editor: "none"`` in the manifest means there's no tabbed editor
          // surface — but the behavior hook can still inject custom UI via
          // ``contentComponent`` (a package's own interface, etc.).
          // Without this branch that UI would be silently dropped because
          // ``contentComponent`` is otherwise only rendered inside NodeEditor's
          // output tab. ``noContent`` containers
          // legitimately return ``undefined`` here — they're icon-only.
          // In a notebook cell the body takes the height its kind gets there
          // (a table its own, up to a cap, scrolling inside past it). With no
          // interface here, what the node needs is all there is to show.
          notebookOn && behavior.contentComponent ? (
            <div className="curio-notebook-body" style={notebookOutputBox(descriptor.id, behavior.viewRows)}>
              {behavior.contentComponent}
            </div>
          ) : (behavior.contentComponent
            ?? (output?.code === NEEDS_PACKAGE && output.missingModule ? <NeededPackage notice={output.missingModule} /> : null))
        )}
        </ErrorBoundary>
        </BodyWithOutcome>

        {!dashboardOn && !notebookOn && adapter.outputIconType && <OutputIcon type={adapter.outputIconType as TIconCardinality} />}
      </NodeContainer>

      {/* Agents attached to this node render as avatars at its bottom edge,
          below the badge of an agent's selection in one of its views. */}
      {!dashboardOn && (
        <NodeAgentBadges nodeId={data.nodeId} selections={data.sharedSelections} behavior={descriptor.behavior} />
      )}
    </div>
  );
});

export default UniversalNode;
