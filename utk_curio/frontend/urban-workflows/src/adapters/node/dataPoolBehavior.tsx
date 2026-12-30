import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { useEdges } from 'reactflow';
import { NodeBehaviorHook } from '../../registry/types';
import useTableData from '../../hook/useTableData';
import { ICodeData, ICodeDataContent } from '../../types';
import { IPropagation, useFlowContext } from '../../providers/FlowProvider';
import type { IInteraction } from '../../providers/flow/flowTypes';
import {
  byNewestHeld, deliveriesOver, interactionRoutes, sameDelivery, staysNewest, type InteractionRoute,
} from '../../providers/flow/interactionRoutes';
import DataPoolContent from './components/DataPoolContent';
import { hasIncomingEdge, incomingSourceIds, NODE_EMPTY_COPY, resolveNodeEmptyReason } from '../../utils/nodeEmptyState';
import { useGrammarInputState } from '../../hook/useGrammarInputState';
import { reportNodeRuntime } from '../../services/nodeRuntimeReport';
import { ResolutionType } from '../../constants';
import { echoedCircles } from '../../utils/selectionEcho';
import { columnRows, featureRows, isActiveSelect, matchSelections } from '../../utils/selectionMatch';
import { dataPoolMode, DataPoolModes } from '../../utils/dataPoolSpec';
import { registerNodeSettingWriter } from '../../utils/nodeSettingsWriters';
import { copyForFlags, noFlags } from '../../utils/poolFlagCopy';
import { poolTabKind } from '../../utils/poolTabs';
import { sandboxArtifactId } from '../../utils/flowOutputRef';
import { byAutkLayer } from '../../utils/autkSelects';
import { isDrawnAgainReport } from '../../utils/references/selectionTags';

/** What a pool knows a chart by: its node, and the view, when the edge leaves the dot of one view of an Autark node. */
const chartOf = (nodeId: unknown, view?: string | null): string => JSON.stringify([nodeId, view ?? null]);

/** The charts joined to a pool by an interaction edge (`chartOf`), each with its route into the pool. */
function interactionPeers(edges: readonly any[], poolId: string): Map<string, InteractionRoute> {
  const into = [...interactionRoutes(edges).values()].filter(({ to }) => to === poolId);
  return new Map(into.map((route) => [chartOf(route.from, route.fromView), route]));
}

/** What the *peers* left of the node that told *selection* still give a pool of it, once its own chart's edge went. */
function stillGiven(selection: any, peers: Map<string, InteractionRoute>): IInteraction | undefined {
  const routes = [...peers.values()].filter(({ from }) => from === selection.nodeId);
  return deliveriesOver(selection.nodeId, selection.details, routes).find((given) => sameDelivery(given, selection));
}

/**
 * Takes *given* in among *held*, each chart's latest selection (`chartOf`),
 * newest last: last, or, while the newest stays it (`staysNewest`), where its
 * chart's was, else first.
 */
function takeIn(held: Map<string, any>, given: any): void {
  const chart = chartOf(given.nodeId, given.fromView);
  const stays = staysNewest(Array.from(held.values()).pop(), given);
  const after = stays && !held.has(chart) ? Array.from(held) : [];
  if (!stays) held.delete(chart);
  held.set(chart, given);
  for (const [other, selection] of after) {
    held.delete(other);
    held.set(other, selection);
  }
}

export const useDataPoolBehavior: NodeBehaviorHook = (data) => {
  // Which empty state to show turns on whether anything is wired in, which
  // only the graph knows (#224).
  const poolEdges = useEdges();
  const connected = hasIncomingEdge(poolEdges, data.nodeId);
  // A failed upstream node propagates nothing, so "no input" is ambiguous
  // between never-run and ran-and-failed. The exec status is the only place
  // that difference is recorded (#347).
  const { projectId: flowProjectId, nodeExecStatus, updateDataNode } = useFlowContext();
  const upstreamErrored = incomingSourceIds(poolEdges, data.nodeId).some(
    (sourceId) => nodeExecStatus?.[sourceId] === "errored",
  );
  // On a dashboard: a viewer's run making the rows, or why it stopped before
  // them, and how far the downloads of the steps above have come.
  const { upstreamRunning, upstreamStopped, upstreamDownloads, onDashboard } = useGrammarInputState(data.nodeId);
  // A fresh list each render: the content below changes with what it says.
  const downloadsSaid = upstreamDownloads.join("\n");
  const [output, setOutput] = useState<ICodeData>({ code: '', content: '' });

  // How the selections that reach the pool combine: the selects of one chart,
  // and the charts with each other. Read from the node, where the selects in
  // the body save them and TrillGenerator writes them (metadata.dataPool).
  const savedModes = (data as { dataPool?: DataPoolModes }).dataPool;
  const insideChartMode = dataPoolMode(savedModes?.insideChart);
  const betweenChartsMode = dataPoolMode(savedModes?.betweenCharts);
  // Each select picks its own mode; an agent's applied change can pick both,
  // so the modes picked go into the node in one change, over the ones it holds.
  const saveModes = useCallback((picked: DataPoolModes) => {
    const next: DataPoolModes = { ...(savedModes ?? {}) };
    let changed = false;
    for (const key of ['insideChart', 'betweenCharts'] as const) {
      if (picked[key] === undefined) continue;
      const mode = dataPoolMode(picked[key]);
      if (mode === dataPoolMode(savedModes?.[key])) continue;
      next[key] = mode;
      changed = true;
    }
    if (changed) updateDataNode(data.nodeId, { ...data, dataPool: next });
  }, [data, savedModes, updateDataNode]);
  const onInsideChartModeChange = useCallback((value: string) => saveModes({ insideChart: value }), [saveModes]);
  const onBetweenChartsModeChange = useCallback((value: string) => saveModes({ betweenCharts: value }), [saveModes]);
  // An agent's applied change picks the modes as the selects do
  // (utils/nodeSettingsWriters).
  const saveModesRef = useRef(saveModes);
  saveModesRef.current = saveModes;
  useEffect(
    () => registerNodeSettingWriter(data.nodeId, 'dataPool', (modes) => saveModesRef.current(modes)),
    [data.nodeId],
  );

  const {
    createTableData,
    processDataAsync,
    activeTab,
    setActiveTab,
    tabData,
    numbers,
  } = useTableData({ data });

  // Tracks the most recent in-flight processDataAsync so Run All can wait for
  // it. Without this, UniversalNode sees no `sendCode` for the pool and calls
  // signalNodeExecDone immediately — the next topological level then runs
  // before the pool's async fetch has propagated output to its children, and
  // downstream code nodes crash on `input_0=None`.
  const inflightRef = useRef<Promise<any> | null>(null);
  // While the rows of the input that just arrived are read: the pool says what
  // it shows is coming, not that the input came back empty. Told in the render
  // that brings the input, not an effect after it: an input is read once the
  // read of it, the latest, has settled. Nothing is read before the first.
  const [readInput, setReadInput] = useState<unknown>(null);
  const reading = data.input != null && data.input !== '' && data.input !== readInput;
  // Whether a selection has reached the pool since its input did: a chart's,
  // over an interaction edge, or a linked pool's, propagated here. Its body
  // then shows the pool's own table, with the flags the selection set, and
  // the server's preview of its input until then (components/DataPoolContent).
  // A new input shows its preview again.
  const [selectionShown, setSelectionShown] = useState(false);
  // True once any feature has been marked interacted="1" so that a subsequent
  // "clear brush" (UNDETERMINED signal) still resets features to "0".
  const anyInteractedRef = useRef(false);
  // The input and propagation toggle the last run saw. A run that another
  // pool's propagation started (the toggle flipped, the input did not change)
  // re-emits the same rows, and so does one fed by an upstream pool's echo.
  const lastRunRef = useRef<{ input: unknown; propagation: unknown } | null>(null);
  // Each linked chart's latest selection, by its chart (`chartOf`), oldest
  // first. FlowProvider hands the pool only the selection that just changed;
  // a merge combines it with the ones the other charts still hold.
  const selectionsRef = useRef(new Map<string, any>());
  // The delivery already taken in, so a mode change resolves the same
  // selections again without counting the last one as new.
  const deliveredRef = useRef<unknown>(undefined);
  // A chart whose interaction edge to the pool is removed, or that is
  // deleted, takes its selection with it: no merge goes on combining a chart
  // that is no longer linked, and the pool resolves what it still holds at
  // once, so the nodes it feeds stop showing that chart's picks. A selection
  // another edge of the same node still carries stays, as that chart's.
  const peers = useMemo(() => interactionPeers(poolEdges, data.nodeId), [poolEdges, data.nodeId]);
  const peersRef = useRef(new Map<string, InteractionRoute>());
  const [peerLeft, setPeerLeft] = useState(0);
  // The older selection the pool went back to when the chart of the newest left.
  const wentBackToRef = useRef<unknown>(undefined);
  useEffect(() => {
    const linked = new Set([...peersRef.current.values()].map(({ from }) => from));
    peersRef.current = peers;
    const held = selectionsRef.current;
    const kept = new Map<string, any>();
    for (const [chart, selection] of held) {
      if (peers.has(chart) || !linked.has(selection.nodeId)) {
        kept.set(chart, selection);
        continue;
      }
      const given = stillGiven(selection, peers);
      const other = given && chartOf(given.nodeId, given.fromView);
      if (other && !held.has(other)) kept.set(other, { ...selection, fromView: given.fromView });
    }
    selectionsRef.current = kept;
    if (kept.size < held.size) {
      const [newest, before] = [kept, held].map((all) => Array.from(all.values()).pop());
      if (newest?.details !== before.details) wentBackToRef.current = newest?.details;
      setPeerLeft((count) => count + 1);
    }
  }, [peers]);

  useEffect(() => {
    const hasInput = (() => {
      if (data.input == null || data.input === "") return false;
      if (typeof data.input !== "object") return true;
      const input = data.input as { dataType?: string; data?: unknown[] };
      // A bundle of several inputs holds one once a circle has; a Python
      // node's tuple, an output that names its artifact, is one.
      if (input.dataType === "outputs" && sandboxArtifactId(input) === null) {
        return Array.isArray(input.data) && input.data.length > 0;
      }
      return Object.keys(input).length > 0;
    })();

    if (!hasInput) {
      setOutput({ code: "", content: "" });
      // Nothing in it to read.
      setReadInput(data.input);
      setSelectionShown(false);
      return;
    }

    const last = lastRunRef.current;
    // Another pool's selection, propagated here: the same input, the toggle flipped.
    const propagated = last != null && last.input === data.input && last.propagation !== data.newPropagation;
    const selectionEcho = echoedCircles(data.input, last?.input).length > 0 || propagated;
    lastRunRef.current = { input: data.input, propagation: data.newPropagation };
    // A new input shows its preview again.
    if (!propagated) setSelectionShown(false);

    let cancelled = false;
    const input = data.input;
    const p = processDataAsync({ selectionEcho });
    inflightRef.current = p;
    (async () => {
      try {
        const result = await p;
        if (!cancelled) {
          setOutput(result as ICodeData);
          // The flags a linked pool's selection set show once they are read.
          if (propagated) setSelectionShown(true);
        }
      } finally {
        if (inflightRef.current === p) {
          inflightRef.current = null;
          // A failed read ends it too: the pool then says what it has.
          setReadInput(input);
        }
      }
    })();
    return () => { cancelled = true; };
  }, [data.input, data.newPropagation]);

  // Run All path. UniversalNode wires this as `sendCode` so it skips the
  // immediate signalNodeExecDone and shows the "exec" indicator on the pool.
  // signalNodeExecDone for the pool then fires from applyNewOutput (providers/flow/useApplyOutput.ts)
  // *after* processDataAsync has propagated downstream — so the next level
  // only triggers once children's data.input is set. In the common Run All
  // path, the data-input effect above has already published a promise on
  // inflightRef before this callback runs (effects fire in declaration order
  // and the behavior hook is registered before UniversalNode's triggerExec
  // effect), so we just await it. Falls through to a fresh fetch when
  // triggered without a data-input change (e.g. a second Run All click).
  const sendCodeOverride = useCallback(async () => {
    if (inflightRef.current) return inflightRef.current;
    const p = processDataAsync();
    inflightRef.current = p;
    try {
      const result = await p;
      setOutput(result as ICodeData);
    } finally {
      if (inflightRef.current === p) inflightRef.current = null;
    }
  }, [processDataAsync]);

  useEffect(() => {
    if (output.content != "" && data.interactions != undefined) {

      // Take in what was just delivered, newest last (`takeIn`). The chart that
      // just selected is the newest entry, priority 1; every other chart's
      // latest selection is priority 0. A merge resolves them all. OVERWRITE
      // resolves the newest alone, as it resolved the delivery alone before, so
      // a layer no chart just selected keeps its flags. What a chart told by
      // itself is resolved with those newer than it, each layer by the newest
      // on it: a map drawn again takes its lost pick off its own layer.
      const held = selectionsRef.current;
      const told = new Set<unknown>();
      if (data.interactions !== deliveredRef.current) {
        deliveredRef.current = data.interactions;
        const delivered = (data.interactions as any[])
          .filter(Boolean)
          .sort((a, b) => (a.priority === 1 ? 1 : 0) - (b.priority === 1 ? 1 : 0))
          .sort(byNewestHeld(Array.from(held.values())));
        for (const interaction of delivered) {
          takeIn(held, interaction);
          told.add(interaction);
        }
      }
      const kept = Array.from(held.values());
      // No linked chart holds a selection any more: every layer's flags go.
      const nothingHeld = kept.length === 0;
      const latest = kept.length > 0 ? { ...kept[kept.length - 1], priority: 1 } : undefined;
      // The first of those just told; none, -1, the newest alone.
      const from = kept.findIndex((interaction) => told.has(interaction));
      const interactions: any[] = betweenChartsMode === ResolutionType.OVERWRITE
        ? kept.slice(from).map((interaction) => ({ ...interaction, priority: 1 }))
        : kept.map((interaction, index) => (index === kept.length - 1 ? latest : { ...interaction, priority: 0 }));

      // Skip purely initialising/empty signals (e.g. Vega's UNDETERMINED emit on
      // setup) when no features are currently marked, so the O(n) marking loop
      // and clone don't run on every mount. If features were previously marked
      // interacted="1" we still need to process to reset them to "0" (clear brush).
      const hasRealInteraction = interactions.some((interaction: any) =>
        Object.values(interaction?.details ?? {}).some((detail: any) => isActiveSelect(detail)),
      );
      if (!hasRealInteraction && !anyInteractedRef.current) return;

      // Each incoming interaction with the layer it targets, in the order held,
      // so multi-layer wrappers can route a brush on (say) roads to the roads
      // features only, not surface. An Autark node of several views sends a
      // select per view, each for its own layer (utils/autkSelects).
      // Interactions without a `layerRef` (Vega, plain Python dataframes) name
      // no layer and fall back to the legacy first-layer behavior so existing
      // single-layer flows are unaffected.
      const routed = byAutkLayer(interactions);

      // The flags go on a copy of the output, never on the output itself:
      // what the pool sent before is still held downstream (utils/poolFlagCopy).
      // The whole wrapper is re-emitted so sibling layers in an `outputs`
      // envelope survive the round-trip (surface/parks/water for road brushes).
      const rawContent = output.content as any;
      const isOutputsWrapper =
        typeof rawContent === 'object' &&
        rawContent.dataType === 'outputs' &&
        Array.isArray(rawContent.data);
      const clonedOutput = isOutputsWrapper
        ? { ...rawContent, data: rawContent.data.map(copyForFlags) }
        : copyForFlags(rawContent);
      // For multi-layer `outputs` wrappers, process each layer independently;
      // for single-layer wrappers (geodataframe / dataframe), there's just one
      // pass and the behavior matches the pre-multilayer code exactly.
      const layers: ICodeDataContent[] = isOutputsWrapper ? clonedOutput.data : [clonedOutput];

      // Propagation accumulates across all processed layers — historically a
      // dataframe-only feature that other pools downstream consume via
      // applyNewPropagation, so its shape doesn't change here.
      let propagationObj: IPropagation = {
          nodeId: data.nodeId,
          propagation: {},
      };

      let anyInteractedThisEvent = false;

      for (let layerIdx = 0; layerIdx < layers.length; layerIdx++) {
      const parsedInput = layers[layerIdx];
      const layerName = (parsedInput as any).layerName;

      // Pick which interactions apply to this layer.
      //
      // Single-layer wrapper: there's only one place the interactions can land,
      // so route every interaction to it regardless of whether the autk-grammar
      // emit used an "input_<k>" dataRef (Vega/Python flows) or the actual
      // table name (single-layer autk compute). This keeps interaction-vega-autark
      // and interaction-autark working without per-example dataRef alignment.
      //
      // Multi-layer wrapper: match interactions to layers by name. Interactions
      // whose layerRef doesn't match any layer in the wrapper are dropped (the
      // source explicitly named a target that isn't here). No-layerRef
      // interactions still fall through to data[0] so existing Vega flows are
      // unaffected even when promoted to a multi-layer wrapper later.
      let interactionsForLayer: any[];
      if (layers.length === 1) {
        interactionsForLayer = interactions;
      } else {
        interactionsForLayer = routed
          .filter(({ layer }) => layer === layerName || (layerIdx === 0 && layer === undefined))
          .map(({ selection }) => selection);
      }
      if (interactionsForLayer.length === 0 && !nothingHeld) continue;

      let columns: string[] = [];
      let dfIndices: string[] = [];

      if (parsedInput.dataType == "dataframe") {
          columns = Object.keys(parsedInput.data);
          dfIndices = Object.keys(parsedInput.data[columns[0]]);
      }

      // Which rows the selections pick out, resolved within each chart and
      // across charts: the matcher a chart joined by a direct interaction edge
      // uses too (utils/selectionMatch).
      const rows = parsedInput.dataType == "geodataframe"
          ? featureRows(parsedInput.data)
          : parsedInput.dataType == "dataframe"
              ? columnRows(parsedInput.data)
              : { count: 0, value: () => undefined };
      const interactedList: number[] = matchSelections(interactionsForLayer, rows, {
          plot: insideChartMode,
          between: betweenChartsMode,
      });

      // O(1) lookup replaces O(n) Array.includes inside the marking loop below.
      const interactedSet = new Set<number>(interactedList);

      // A dataframe holds its flags in a column; a geodataframe's are on each
      // feature's properties, below.
      if (parsedInput.dataType == "dataframe") parsedInput.data.interacted = noFlags(parsedInput.data);

      let objectsCounter = 0;

      if (parsedInput.dataType == "dataframe")
          objectsCounter = dfIndices.length;
      else if (parsedInput.dataType == "geodataframe")
          objectsCounter = parsedInput.data.features.length;

      // A selection names rows, so a building layer is flagged by row too:
      // each of its parts is a row, and the plot and the map name parts (#536).
      for (let i = 0; i < objectsCounter; i++) {
          if (interactedSet.has(i)) {
              if (parsedInput.dataType == "dataframe") {
                  parsedInput.data.interacted[dfIndices[i]] = "1"; // 1 -> interacted with

                  if (parsedInput.data.linked != undefined) {
                      for (const index of parsedInput.data.linked[
                          dfIndices[i]
                      ]) {
                          propagationObj.propagation[index] = "1";
                      }
                  }
              } else if (parsedInput.dataType == "geodataframe") {
                  parsedInput.data.features[i].properties.interacted = "1"; // 1 -> interacted with
                  if (parsedInput.data.features[i].properties.linked != undefined) {
                      for (const index of parsedInput.data.features[i].properties.linked) {
                          propagationObj.propagation[index] = "1";
                      }
                  }
              }
          } else {
              if (parsedInput.dataType == "dataframe") {
                  parsedInput.data.interacted[dfIndices[i]] = "0"; // 0 -> not interacted with
                  if (parsedInput.data.linked != undefined) {
                      for (const index of parsedInput.data.linked[dfIndices[i]]) {
                          propagationObj.propagation[index] = "0";
                      }
                  }
              } else if (parsedInput.dataType == "geodataframe") {
                  parsedInput.data.features[i].properties.interacted = "0";
                  if (parsedInput.data.features[i].properties.linked != undefined) {
                      for (const index of parsedInput.data.features[i].properties.linked) {
                          propagationObj.propagation[index] = "0";
                      }
                  }
              }
          }
      }

      if (interactedList.length > 0) anyInteractedThisEvent = true;
      }  // for layerIdx

      anyInteractedRef.current = anyInteractedThisEvent;

      setOutput({ code: "success", content: clonedOutput });
      // The pool's own table shows the flags in place of the preview.
      setSelectionShown(true);
      if (typeof data.outputCallback === 'function') {
        // The same rows with new flags: linked charts swap them in and
        // highlight, they do not redraw (utils/selectionEcho). The echo names
        // the chart that just selected, under every mode: that chart already
        // shows its own selection, and a plot's brush IS its selection, so it
        // leaves the echo alone (#541) while the other charts show the rows
        // the modes resolved. One a draw told is named as no chart's: a map
        // drawn again, its pick lost, still shows the old flags. So is one the
        // pool went back to: its chart still shows the picks of the one that left.
        const wentBack = latest?.details === wentBackToRef.current;
        const selectionSource = wentBack || isDrawnAgainReport(latest?.details) ? undefined : latest?.nodeId;
        data.outputCallback(data.nodeId, clonedOutput,
          selectionSource ? { selectionEcho: true, selectionSource } : { selectionEcho: true });
      }

      // call callback propagation
      if (typeof data.propagationCallback === 'function') {
        data.propagationCallback(propagationObj);
      }
    }
    // A mode chosen in the body, or a chart that left, resolves the
    // selections the pool holds again.
  }, [data.interactions, insideChartMode, betweenChartsMode, peerLeft]);

  const tableData = useMemo(() => {
    // output.content is always a data object (never a JSON string) so we can
    // use it directly — mirroring the original DataPoolNode useEffect([output]).
    // For multi-input the content is {dataType:"outputs", data:[...]}: pick the
    // active tab's item; for single input use it as-is.
    if (output.content && output.content !== '') {
      const content = output.content as any;
      const source: ICodeDataContent =
        content.dataType === 'outputs'
          ? content.data[parseInt(activeTab)]
          : content;
      if (source) return createTableData(source);
    }
    // Fallback to tabData before output is first populated
    const displayTable = tabData[parseInt(activeTab)];
    if (displayTable) return createTableData(displayTable as ICodeDataContent);
    return [];
  }, [output, tabData, activeTab, createTableData]);

  // dev/138 (closes dev/137 F1): the pool is the node that DETECTS a bad
  // input — "this input is not tabular data" is its own sentence — and it
  // reported nothing to the journal, because its outcome lives in this
  // behavior's local state rather than in `nodeState.output`, so dev/135's
  // reporter never fired for it. In the owner's `edd71e67` the pool was the
  // only node that knew the upstream had produced something unusable.
  //
  // Only the two REAL failures are reported. A pool that is not wired yet owes
  // nothing, and one whose upstream has not run is waiting rather than broken
  // — its upstream reports its own outcome. Each is judged as its body shows
  // it: the active tab's rows, a value's tab as no table, and a raster's tab,
  // which has no rows, as what the pool hands on.
  useEffect(() => {
    const hasInput = data.input != null && data.input !== "";
    const activeKind = tabData.length > 0 ? poolTabKind(tabData[parseInt(activeTab) || 0]) : null;
    const found = resolveNodeEmptyReason({
      connected,
      upstreamErrored,
      hasInput,
      reading,
      tabular: tabData.length > 0 && activeKind !== "value",
      rowCount: tableData.length,
    });
    const reason = activeKind === "raster" && found === "no-rows" ? null : found;
    // An upstream failure is the upstream's to report, like a node that has
    // not run yet (#347), and an input still being read has no outcome yet.
    if (
      reason === "disconnected" ||
      reason === "upstream-not-run" ||
      reason === "upstream-errored" ||
      reason === "upstream-running"
    )
      return;
    const projectId = (data as { projectId?: string }).projectId ?? flowProjectId;
    if (!projectId) return;
    if (reason === null) {
      void reportNodeRuntime({
        dataflowId: projectId, nodeId: data.nodeId, status: "ok",
        outputType: (data.input as { dataType?: string } | null)?.dataType ?? "",
      });
      return;
    }
    const copy = NODE_EMPTY_COPY[reason];
    void reportNodeRuntime({
      dataflowId: projectId,
      nodeId: data.nodeId,
      status: "error",
      message: `${copy.title} — ${copy.hint}`,
      kind: `bad-input:${reason}`,
    });
  }, [connected, upstreamErrored, data, tabData, activeTab, reading, tableData.length, flowProjectId]);

  // Memoize so the JSX reference is stable across re-renders. NodeEditor
  // auto-switches to the "output" tab whenever `contentComponent` changes
  // identity — without this, any re-render (e.g. React Flow deselecting the
  // node on a pane click) would yank the user out of the code editor.
  const contentComponent = useMemo(
    () => (
      <DataPoolContent
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        tabData={tabData}
        numbers={numbers}
        tableData={tableData}
        selectionShown={selectionShown}
        data={data}
        connected={connected}
        upstreamErrored={upstreamErrored}
        upstreamRunning={upstreamRunning}
        upstreamStopped={upstreamStopped}
        upstreamDownloads={upstreamDownloads}
        reading={reading}
        onDashboard={onDashboard}
        insideChartMode={insideChartMode}
        betweenChartsMode={betweenChartsMode}
        onInsideChartModeChange={onInsideChartModeChange}
        onBetweenChartsModeChange={onBetweenChartsModeChange}
      />
    ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      activeTab, setActiveTab, tabData, numbers, tableData, selectionShown, data, connected, upstreamErrored, upstreamRunning, upstreamStopped,
      downloadsSaid, reading, onDashboard, insideChartMode, betweenChartsMode, onInsideChartModeChange,
      onBetweenChartsModeChange,
    ],
  );

  return {
    contentComponent,
    sendCodeOverride,
    setOutputCallbackOverride: setOutput,
    outputOverride: output,
    setSendCodeCallbackOverride: () => {},
  };
}
