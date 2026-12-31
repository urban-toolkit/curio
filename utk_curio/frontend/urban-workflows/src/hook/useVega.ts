import React, { useEffect, useState } from "react";
import { NodeType, VisInteractionType } from "../constants";
import { useProvenanceContext } from "../providers/ProvenanceProvider";

import { formatDate, mapTypes } from "../utils/formatters";
import { useFlowContext } from "../providers/FlowProvider";
import { useToastContext } from "../providers/ToastProvider";
import { applyContainerSizing, createFlipGuard, fitsItsContainer, refitToContainer, settleFit } from "../utils/vegaSpecSizing";
import type { RenderCounts } from "../utils/renderOutcome";
import { injectInputs, prepareVegaInputs, rowsDrawn, rowsInHand, usesNamedDatasets, type VegaDataset } from "../utils/vegaInput";
import { DEFAULT_INPUT_DATASET } from "../utils/vegaGeoSpec";
import { INPUTS_DATASET } from "../utils/vegaDatasets";
import { tabNumbers } from "../utils/poolNumbers";
import { inputTableName } from "../contracts/autkGrammar";
import { usableCounts } from "../utils/vegaUsableRows";
import { selectionsForTable } from "../utils/autkSelects";
import { isActiveSelect, matchSelections, objectRows, selectIndices, type SelectDetail } from "../utils/selectionMatch";
import { columnsOfRows, outdateReport, provideViewRows } from "../utils/references/viewSelections";
import { providePicture, vegaPicture } from "../utils/viewPictures";
import { DRAWN_AGAIN, FOR_OTHERS, rowsHeldBy, selectionSize, selectsNow, tagsOnView } from "../utils/references/selectionTags";
import {
  AGENT_CHANGE,
  NODE_VIEW,
  agentChangeWasShown,
  agentSelectionOf,
  onShowAgentSelection,
  rowsOfAgentSelection,
  setAgentSelectionStatus,
  valuesHere,
  type AgentSelectionEntry,
} from "../utils/references/agentSelections";
import {
  brushesInFilteredPlots,
  carriedSelections,
  heldOf,
  isPointSelection,
  pointStoreOf,
  pointStoreTuples,
  pointValues,
  selectsForOthers,
  showsSelectedRows,
  startingSelects,
  viewSelects,
  withMovedIds,
  type PointStore,
  type SelectType,
} from "../utils/vegaSelects";
import { holdBrushes } from "../utils/vegaBrushes";
import { echoedCircles, isSelectionEcho, onCircle, selectionEchoSource } from "../utils/selectionEcho";
import type { ScenarioLabel } from "../utils/scenarios/scenarioColors";
import type { NodeEmptyReason } from "../utils/nodeEmptyState";
import { resolveGrammarEmptyReason } from "../utils/nodeEmptyState";
import { clearEmptyState, writeEmptyState } from "../utils/writeEmptyState";
import { reachVegaTooltips, vegaTooltipHandler } from "../components/tooltip/vegaTooltip";

// const schema = require('./vega-schema.json');
const vega = require("vega");
const lite = require("vega-lite");

/** How vega's error begins for a dataset a view does not hold. */
const UNRECOGNIZED_DATASET = "Unrecognized data set";

if (typeof window !== 'undefined') {
  (window as any).__curio_vega = vega;
  (window as any).__curio_vegaLite = lite;
}

/**
 * A view that cannot fetch anything.
 *
 * Only the TOP-LEVEL `data` is replaced with the rows Curio resolved, so a
 * reference nested inside a layer, a lookup transform, a `datasets` block or a
 * topojson source survives compilation and vega's default loader fetches it
 * while the chart renders. On a dashboard that is wrong twice over: the page is
 * served complete and must reach nothing, and it is opened by whoever holds the
 * link, so a URL in somebody's saved spec would be fetched by every viewer.
 *
 * Refusing is better than ignoring. The chart shows vega's own error for the
 * reference it could not load, which says which one it was, rather than drawing
 * a layer short and looking merely wrong.
 *
 * Built on first use rather than at import: several suites mock `vega` down to
 * the handful of members they need, and a module-level `vega.loader(...)` call
 * makes importing this file throw in every one of them.
 */
let offlineViewOptions: { loader: unknown } | undefined;

function offlineViewOptionsOnce() {
  if (!offlineViewOptions) {
    offlineViewOptions = {
      loader: vega.loader({
        load: (uri: string) =>
          Promise.reject(
            new Error(
              `This dashboard cannot load ${uri}: a published dashboard draws only `
              + `from the data saved with it.`,
            ),
          ),
      }),
    };
  }
  return offlineViewOptions;
}

export const useVega = ({
  data,
  code,
  connected = true,
  upstreamErrored = false,
  upstreamRunning = false,
  upstreamStopped = null,
  upstreamDownloads,
  onDashboard = false,
  hasSpec = true,
  onRedraw,
  inputLabels,
}: {
  data: any;
  code: string;
  /** Is anything wired into this node's input? */
  connected?: boolean;
  /** Did the node feeding this one run and fail? */
  upstreamErrored?: boolean;
  /** On a dashboard, is a viewer's run making this chart's rows? */
  upstreamRunning?: boolean;
  /** On a dashboard, why the viewer's run stopped before this chart, if it did. */
  upstreamStopped?: string | null;
  /** On a dashboard, how far the downloads on first use of the steps above this chart have come. */
  upstreamDownloads?: readonly string[];
  /** A dashboard's tile: it draws by itself, with no play for a visitor to press. */
  onDashboard?: boolean;
  /** Does the editor hold a spec to compile? */
  hasSpec?: boolean;
  /**
   * Hears what a redraw drew when new rows reach a chart that is already
   * compiled. That path never goes through `handleCompileGrammar`, so without
   * it a chart first compiled over zero rows kept saying so after its rows
   * arrived and it drew them.
   */
  onRedraw?: (counts: RenderCounts) => void;
  /**
   * Each input's label, in circle order: the scenario box its node is in
   * (utils/scenarios/inputScenarios). A spec that reads `inputs` names their
   * rows by these, read as each compile and each new input stacks them.
   */
  inputLabels?: readonly ScenarioLabel[];
}) => {
  const onRedrawRef = React.useRef(onRedraw);
  onRedrawRef.current = onRedraw;
  const inputLabelsRef = React.useRef<readonly ScenarioLabel[]>(inputLabels ?? []);
  inputLabelsRef.current = inputLabels ?? [];
  const { showToast } = useToastContext();
  const [interactions, _setInteractions] = useState<any>({}); // {signal: {type: point/interval, data: }} // if type point data contains list of object ids. If type is interval data is an object where each key is an attribute with intervals or lists

  // The chart's view, with every row it draws. Never a state: React keeps the
  // one before beside it, and each function of a render the one of its render.
  const currentViewRef = React.useRef<any>(null);
  // Whether the node is on the page.
  const mountedRef = React.useRef(true);
  /**
   * Takes *view* as the chart's, in place of the one before it, which vega is
   * told is over. A view listens on the window, for the drag of its brush and
   * for the window's size, and watches the size of its mount: one that is
   * replaced and not told so stays in memory with every row it draws, and so
   * does the next, until the page has no more. So does one drawn after the
   * node left the page.
   */
  const setCurrentView = (view: any) => {
    currentViewRef.current?.finalize();
    currentViewRef.current = view;
    if (!mountedRef.current) view.finalize();
  };

  const interactionsRef = React.useRef(interactions);
  const setInteractions = (data: any) => {
    interactionsRef.current = data;
    _setInteractions(data);
  };
  /** The select that holds the chart's selection, by name, and what it holds. */
  const newestSelect = (): [string, any] =>
    Object.entries<any>(interactionsRef.current).find(([, held]) => held.priority === 1) ?? ["", undefined];
  // The selects that hold a person's selection no newer one took the place of, another view's or an agent's, the newest
  // last: a click is the chart's selection again once the pointer leaves a highlight.
  const standingRef = React.useRef<string[]>([]);

  const vgsidToIndexRef = React.useRef<Map<number, number>>(new Map());

  // The spec most recently compiled. `processData` needs it to prepare rows the
  // same way `compileGrammar` did -- hot reload never goes through the latter.
  const lastSpecRef = React.useRef<any>(null);
  // The same spec as vega-lite compiled it, which says how a select holds
  // what it picked (`pointStoreOf`).
  const vegaSpecRef = React.useRef<unknown>(null);
  // The same spec as it was handed in, before its inputs went into it: a view
  // built again for new inputs starts from this, not from the last datasets.
  const authoredSpecRef = React.useRef<string>("null");
  // Its brushes made in a plot that shows only the rows a selection leaves.
  const filteredBrushesRef = React.useRef<ReadonlySet<string>>(new Set());

  // The same spec after container sizing, which says whether the view's width
  // and height follow its mount (#496).
  const sizedSpecRef = React.useRef<Record<string, unknown> | null>(null);
  // Whether a selection changes the size of the chart: one with a size of its
  // own, a view of which shows only selected rows.
  const growsWithSelectionRef = React.useRef(false);

  /** Fits *view* again until its plot holds still, when *spec* fits it to its
   * mount (utils/vegaSpecSizing's settleFit): Vega's one pass can leave the
   * plot laid out for other axis labels than the ones it draws. */
  const settleView = (view: any, spec: Record<string, unknown> | null): Promise<void> =>
    view != null && fitsItsContainer(spec) ? settleFit(view) : Promise.resolve();
  /** The chart as it stands, settled once the runs already asked of it are
   * queued: a mount or window resize also runs vega's own refit from the
   * mount's size (vega-lite's `container:resize` and `window:resize` signal
   * updates), which can undo a settle made before it. */
  const settleSoon = () => {
    window.setTimeout(() => {
      settleView(currentViewRef.current, sizedSpecRef.current).catch(() => undefined);
    }, 0);
  };

  // The rows the view holds, which a direct selection is matched against: the
  // first input's.
  const lastValuesRef = React.useRef<any[]>([]);
  // Every input's rows the view holds, and the input they came from, which
  // tells a selection coming back on one input from new data (#662).
  const heldDatasetsRef = React.useRef<VegaDataset[]>([]);
  const heldInputRef = React.useRef<any>(undefined);
  // The newest input, which a draw can end behind, and the views whose first
  // draw has ended: until then a view's rows are still to go in, and new flags
  // would take their place.
  const inputRef = React.useRef<any>(data.input);
  inputRef.current = data.input;
  const drawnViewsRef = React.useRef(new WeakSet<object>());
  // Whether the view reads its inputs as named datasets (#662), which a new
  // input reaches by building the view again rather than by a hot swap.
  const datasetViewRef = React.useRef(false);
  const incomingSelectionRef = React.useRef<any>(data.interactions);
  incomingSelectionRef.current = data.interactions;
  // Whether a direct selection lit rows in the view, and the first input's
  // rows' own `interacted` flags, by row (a Data Pool's echo, or none): what
  // those rows go back to when the selection is taken away.
  const directAppliedRef = React.useRef(false);
  const inputFlagsRef = React.useRef<unknown[]>([]);
  const keepInputFlags = (rows: unknown) => {
    inputFlagsRef.current = Array.isArray(rows) ? rows.map((row: any) => row?.interacted) : [];
  };
  // Whether a press that began in the chart, such as a drag's, is still down.
  const pressedRef = React.useRef(false);

  /**
   * Sets the `interacted` flag on the rows the view already holds of
   * *dataset*. The rows keep their `_vgsid_`, so a selection made in this
   * chart still finds its marks afterwards. vega-lite builds only the datasets
   * a spec reads, so a view drawing `inputs` alone holds no `input_0`: a
   * dataset the view lacks is skipped, where vega would throw. A chart whose
   * size the selection changes is laid out again: vega keeps one of several
   * views at the size of its first draw, and cuts off what lies past it. Any
   * other keeps its layout, or it would move under a hover (#1097).
   */
  const setInteracted = (view: any, flagOf: (t: any) => string, dataset: string = DEFAULT_INPUT_DATASET) => {
    try {
      view.change(dataset, vega.changeset().modify(() => true, "interacted", flagOf));
    } catch (error: any) {
      if (String(error?.message ?? "").startsWith(UNRECOGNIZED_DATASET)) return Promise.resolve(view);
      throw error;
    }
    if (growsWithSelectionRef.current) view.resize();
    return view.runAsync();
  };

  /**
   * A selection from a chart joined to this one by a direct interaction edge,
   * with no Data Pool between them, or this chart's own, which the flow hands
   * back (providers/flow/interactionRoutes). The rows it picks out are flagged
   * `interacted` in the view as it is, so the spec's `datum.interacted`
   * condition highlights them exactly as it does behind a pool. The chart is
   * never rebuilt for it. Also re-applied after new rows arrive, so a selection
   * that is still active survives an upstream run. It picks out rows of the
   * first input, which a spec reading `inputs` draws there too, under
   * `__input__` 0; the other inputs' rows there keep their flags. A map's pick
   * by row on the table of another input picks out none, unless the first
   * input holds the same rows (utils/autkSelects). When the edge goes, or the
   * chart at its other end, the flow hands an empty list, and the rows go back
   * to the flags the chart's input carries. A view still at its first draw
   * takes it when that ends (compileGrammar).
   */
  const applyDirectSelection = (view: any) => {
    const incoming = incomingSelectionRef.current;
    if (!view || !drawnViewsRef.current.has(view) || !Array.isArray(incoming)) return;
    let flagOf: (t: any) => string;
    if (incoming.length > 0) {
      const tables = heldDatasetsRef.current.map(({ table, values }) => ({ name: table, held: values }));
      const onFirst = selectionsForTable(incoming, tables, 0, objectRows);
      const picked = new Set(matchSelections(onFirst, objectRows(lastValuesRef.current)));
      flagOf = (t: any) => (picked.has(t.__row_index__) ? "1" : "0");
      directAppliedRef.current = true;
    } else if (directAppliedRef.current) {
      flagOf = (t: any) => String(inputFlagsRef.current[t.__row_index__] ?? "0");
      directAppliedRef.current = false;
    } else {
      return;
    }
    setInteracted(view, flagOf);
    if (heldDatasetsRef.current.some((d) => d.name === INPUTS_DATASET)) {
      setInteracted(view, (t: any) => ((t.__input__ ?? 0) === 0 ? flagOf(t) : t.interacted), INPUTS_DATASET);
    }
  };

  /**
   * The selection the newest input brings back from a Data Pool, put in the
   * view: the same rows with new `interacted` flags. Fresh rows would get
   * fresh `_vgsid_` ids, and a selection made in this chart (a hovered bar)
   * would then match none of them (#535), so only the flags change. The rows
   * stay the view's own. With several inputs only those it came back on change
   * their flags, and no other is read, which can take a fetch; the nodes below
   * then get them all again, as a draw hands them on. A view still at its
   * first draw takes it when that ends (compileGrammar). False when the view
   * holds other rows.
   *
   * The chart's own brush in a plot that shows only selected rows
   * (`brushesInFilteredPlots`) goes in once its press ends: until then, the rows
   * it has yet to reach would go from under the pointer.
   */
  const takeSelection = (): boolean => {
    const view = currentViewRef.current;
    const input = inputRef.current;
    const echoed = input === heldInputRef.current ? [] : echoedCircles(input, heldInputRef.current);
    if (echoed.length === 0 || !view || !drawnViewsRef.current.has(view)) return true;
    // Each by its number, as its dataset is named: a Data Pool counts its tables with no rows.
    const numbers = tabNumbers(Math.max(...echoed) + 1, input?.noRows);
    const circles = echoed.map((at) => numbers[at]);
    const echoRows = new Map(echoed.map((at) => [numbers[at], rowsInHand(onCircle(input, at))]));
    const heldRows = (circle: number) => heldDatasetsRef.current.find((d) => d.name === inputTableName(circle))?.values;
    const viewHoldsThem = Array.from(echoRows).every(
      ([circle, rows]) => rows !== null && rows.length === heldRows(circle)?.length,
    );
    if (!viewHoldsThem) return false;
    const source = selectionEchoSource(input, heldInputRef.current);
    if (pressedRef.current && filteredBrushesRef.current.has(newestSelect()[0]) && source === data.nodeId) return true;
    if (source !== undefined && source !== data.nodeId
      && Array.from(echoRows.values()).some((rows) => rows?.some((row: any) => row?.interacted === "1"))) standingRef.current = [];
    heldInputRef.current = input;
    if (echoRows.has(0)) keepInputFlags(echoRows.get(0));
    const flagOf = (t: any, circle: number) => echoRows.get(circle)?.[t.__row_index__]?.interacted ?? t.interacted;
    const flagRows = (circle: number) => setInteracted(view, (t: any) => flagOf(t, circle), inputTableName(circle));
    const [first, ...others] = circles;
    // A spec reading `inputs` draws those inputs' rows there too.
    const stacked = heldDatasetsRef.current.some((d) => d.name === INPUTS_DATASET);
    others.reduce((flagged, circle) => flagged.then(() => flagRows(circle)), flagRows(first))
      .then(() => stacked ? setInteracted(view, (t: any) => flagOf(t, t.__input__), INPUTS_DATASET) : undefined)
      .then(() => applyDirectSelection(view));
    if (!isSelectionEcho(input)) data.outputCallback(data.nodeId, input, { ranNothing: true });
    return true;
  };
  const takeSelectionRef = React.useRef(takeSelection);
  takeSelectionRef.current = takeSelection;

  // A press in the chart, whose release takes the selection that waited for it.
  useEffect(() => {
    const el = document.getElementById("vega" + data.nodeId);
    const press = () => {
      pressedRef.current = true;
    };
    const release = () => {
      if (!pressedRef.current) return;
      pressedRef.current = false;
      takeSelectionRef.current();
    };
    el?.addEventListener("pointerdown", press, true);
    window.addEventListener("pointerup", release, true);
    window.addEventListener("pointercancel", release, true);
    return () => {
      el?.removeEventListener("pointerdown", press, true);
      window.removeEventListener("pointerup", release, true);
      window.removeEventListener("pointercancel", release, true);
    };
  }, []);

  // Why the node body is blank, when it is. Persistent, unlike a toast.
  const [emptyReason, setEmptyReason] = useState<NodeEmptyReason | null>(null);
  const [emptyDetail, setEmptyDetail] = useState<string | null>(null);
  const hasRunRef = React.useRef(false);

  const setEmptyState = (prepared: { emptyReason?: NodeEmptyReason; detail?: string }) => {
    setEmptyReason(prepared.emptyReason ?? null);
    setEmptyDetail(prepared.detail ?? null);
    renderEmptyState(prepared.emptyReason ?? null, prepared.detail ?? null);
  };

  /** Write the empty state into the div vega renders into (utils/writeEmptyState). */
  const renderEmptyState = (reason: NodeEmptyReason | null, detail: string | null, progress?: readonly string[]) => {
    writeEmptyState(document.getElementById("vega" + data.nodeId), reason, { hint: detail, progress });
  };

  // Build a tupleid → original-index map by traversing the scene graph.
  // vega-lite derives intermediate datasets (e.g. for sorting) whose items have
  // different tuple IDs from the source "input_0" items, so we must read IDs from
  // the actual rendered items. Each item's datum carries __row_index__ (injected
  // before handing values to Vega) which propagates to derived items via rederive.
  // With several inputs only the first input's rows count: a selection reaches
  // a Data Pool as rows of the first input, and the others' indexes restart.
  const buildVgsidMap = (view: any): Map<number, number> => {
    const map = new Map<number, number>();
    const traverse = (node: any) => {
      if (!node) return;
      if (node.items) {
        for (const item of node.items) {
          if (item.datum?.__row_index__ !== undefined && (item.datum.__input__ ?? 0) === 0) {
            const id = item.datum['_vgsid_'];
            if (id !== undefined) map.set(id, item.datum.__row_index__);
          }
          traverse(item);
        }
      }
    };
    try { traverse(view.scenegraph().root); } catch (_) {}
    return map;
  };

  // dev/136: how many marks the view actually DREW. The same walk already
  // visits every scene item for the tupleid map; counting the leaf items whose
  // mark is a real mark type is what tells an empty plot from a drawn one, and
  // an empty plot was reported as `success` until now. Text and rule marks
  // count: an annotation-only chart is not an empty chart.
  const countDrawnMarks = (view: any): number | undefined => {
    let drawn = 0;
    const MARKROLES = new Set([
      'symbol', 'rect', 'line', 'area', 'path', 'arc', 'text', 'rule', 'shape',
      'image', 'trail',
    ]);
    const traverse = (node: any) => {
      if (!node) return;
      if (typeof node.marktype === 'string' && MARKROLES.has(node.marktype)) {
        drawn += Array.isArray(node.items) ? node.items.length : 0;
      }
      if (Array.isArray(node.items)) {
        for (const item of node.items) traverse(item);
      }
    };
    try {
      traverse(view.scenegraph().root);
    } catch (_) {
      return undefined;   // could not count: no claim is made (dev/136)
    }
    return drawn;
  };
  const processData = async () => {
    // hot reload visualizations with new incoming data
    if (currentViewRef.current == null) {
      throw new Error("Current view is not initialized");
    }

    // Must go through the same preparation as compileGrammar, against the same
    // spec. Hot reload bypasses compileGrammar entirely, so parsing the rows
    // any other way here would insert bare, un-rewound geometry into an
    // already-compiled view and break the map on the *second* upstream run
    // only -- which is a miserable thing to debug.
    const prepared = await prepareVegaInputs(data.input, lastSpecRef.current, inputLabelsRef.current);
    const prevView = currentViewRef.current;

    // Several inputs, or a spec that reads its inputs by name: a hot swap
    // reaches one dataset only, so the view is built again from its spec.
    if (datasetViewRef.current || usesNamedDatasets(lastSpecRef.current, prepared.datasets.length)) {
      // A rebuild is a redraw too, and says what it drew. Built first, in its
      // own statement: `f?.(g())` never calls g when there is no f.
      const counts = await compileGrammar(JSON.parse(authoredSpecRef.current));
      onRedrawRef.current?.(counts);
      return;
    }
    setEmptyState(prepared);
    const values = prepared.datasets[0]?.values ?? [];
    lastValuesRef.current = values;
    keepInputFlags(values);
    heldDatasetsRef.current = prepared.datasets;
    heldInputRef.current = data.input;

    let changeset = vega
      .changeset()
      .remove(() => true)
      .insert(values);

    // The same counts compileGrammar returns, so the node judges a redraw by
    // the rule it judged the first draw by (utils/renderOutcome).
    const rowsIn = Array.isArray(values) ? values.length : undefined;
    const { usableRows, usableFields } = usableCounts(values, lastSpecRef.current);

    if (prevView) {
      // Settled before it says what it drew, as a compile is (below): new rows
      // can bring axis labels of another width. A chart with a size of its own
      // is laid out for them in the run that draws them: vega keeps one of
      // several views, such as facets, at the size of its first draw, and cuts
      // off what lies past it.
      const sizedSpec = sizedSpecRef.current;
      if (!fitsItsContainer(sizedSpec)) prevView.resize();
      prevView.change(DEFAULT_INPUT_DATASET, changeset).runAsync().then(() => settleView(prevView, sizedSpec)).then(() => {
        const map = buildVgsidMap(prevView);
        if (map.size > 0) vgsidToIndexRef.current = map;
        applyDirectSelection(prevView);
        takeSelection();
        // The brush, and the agent's selection, over the rows that came.
        brushOverNewRows(prevView);
        void agentOverNewRows(prevView);
        onRedrawRef.current?.(
          prepared.emptyReason != null
            ? {
              rowsIn, drawn: 0, usableRows, usableFields, explanation: prepared.detail,
              ...(prepared.emptyReason === "input-type-rejected" ? { inputProblem: prepared.detail } : {}),
            }
            : { rowsIn, drawn: countDrawnMarks(prevView), usableRows, usableFields },
        );
      });
    }

  };

  // The input before the newest one.
  const inputBeforeRef = React.useRef<any>(undefined);
  useEffect(() => {
    const before = inputBeforeRef.current;
    inputBeforeRef.current = data.input;
    if (currentViewRef.current == null) return;
    // A selection back on the rows the view holds goes in at once, and one on
    // rows a draw under way still brings when that draw ends (compileGrammar).
    if (echoedCircles(data.input, before).length > 0 && (heldInputRef.current !== before || takeSelection())) return;
    // `processData` is async: without the catch its rejection was unhandled and
    // the surrounding try/catch never saw it, so this error path reported
    // nothing at all.
    processData().catch((error: any) => {
      showToast(error.message, "error");
    });
  }, [data.input]);

  useEffect(() => {
    const newest = Array.isArray(data.interactions) ? data.interactions[data.interactions.length - 1] : undefined;
    if (newest && newest.nodeId !== data.nodeId && selectsNow(newest.details)) standingRef.current = [];
    applyDirectSelection(currentViewRef.current);
  }, [data.interactions]);

  // #662: a selection tag on this chart reads the rows its selections are
  // matched against, the first input's, as a direct selection is
  // (utils/references/viewSelections). A point selection names their positions.
  useEffect(
    () =>
      provideViewRows(data.nodeId, () => {
        const values = lastValuesRef.current;
        return Array.isArray(values) && values.length > 0
          ? { rows: objectRows(values), columns: columnsOfRows(values) }
          : null;
      }),
    [data.nodeId],
  );

  // An agent's view.picture sees this chart as this tab shows it, drawn by
  // its own view (utils/viewPictures). A chart has one view, which no name
  // picks.
  useEffect(
    () =>
      providePicture(data.nodeId, async (view) => {
        if (view !== null) return { declined: "no-view" };
        const shown = currentViewRef.current;
        return shown == null ? { declined: "not-drawn" } : vegaPicture(shown);
      }),
    [data.nodeId],
  );


  // The states that exist *before* anything compiles: nothing connected, an
  // upstream that has not run, an empty editor. Nothing else would report these
  // -- `prepareVegaInput` only runs on a compile or an input change -- so the
  // node body would just sit blank, which is the complaint #224 was filed
  // about, still true of the most-used visualisation node. On a dashboard,
  // while a step above the chart downloads what it reads on its first use,
  // "Computing..." says how far that has come on a line under it.
  const downloadsSaid = (upstreamDownloads ?? []).join("\n");
  useEffect(() => {
    if (currentViewRef.current != null) return;
    const reason = resolveGrammarEmptyReason({
      connected,
      upstreamErrored,
      upstreamRunning,
      upstreamStopped,
      onDashboard,
      hasInput: data.input != null && data.input !== "",
      hasSpec,
      hasRun: hasRunRef.current,
      inputProblem: emptyReason,
    });
    if (reason != null) {
      renderEmptyState(
        reason, reason === "upstream-stopped" ? upstreamStopped : emptyDetail,
        reason === "upstream-running" ? upstreamDownloads : undefined,
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connected, upstreamErrored, upstreamRunning, upstreamStopped, downloadsSaid, onDashboard, hasSpec, data.input, emptyReason, emptyDetail]);

  useEffect(() => {
    const el = document.getElementById("vega" + data.nodeId);
    const flipping = createFlipGuard();
    const ro = new ResizeObserver(() => {
      const view = currentViewRef.current;
      if (view != null && el) {
        // A node resized by hand kept its chart's old width: resize() alone
        // never re-reads the mount (#496). Not when the refit is only flipping
        // the mount's scrollbars, which would loop every frame.
        if (!flipping(`${el.clientWidth}x${el.clientHeight}`)) refitToContainer(view, el, sizedSpecRef.current);
        view.resize().runAsync();
        settleSoon();
      }
    });

    if (el) ro.observe(el);
    // vega-lite fits the chart again from its mount on every window resize,
    // with or without a new mount size.
    window.addEventListener("resize", settleSoon);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", settleSoon);
    };
  }, []);



  useEffect(() => {
    data.interactionsCallback(interactions, data.nodeId);
  }, [interactions]);

  const { workflowNameRef, dashboardOn, nodes: flowNodes, clearSelectionTagsOf } = useFlowContext();
  const { nodeExecProv } = useProvenanceContext();
  // #884: the tags that read this chart, and the flow's way to empty them, as
  // they are when the chart draws. A draw that ends after the node left the
  // page changes no tag: a node of the same id may be on the canvas by then.
  const flowNodesRef = React.useRef(flowNodes);
  flowNodesRef.current = flowNodes;
  const clearTagsRef = React.useRef(clearSelectionTagsOf);
  clearTagsRef.current = clearSelectionTagsOf;
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      currentViewRef.current?.finalize();
    };
  }, []);
  const clearTags = () => {
    if (mountedRef.current) clearTagsRef.current?.(data.nodeId);
  };

  // An agent's selection in this chart (an agent's `view.select`): the entry
  // the dataflow holds for the node's view, put in this tab's view over the
  // rows it draws by the chart's point select over the entry's field, as
  // clicks on those rows would, and told to the flow marked as the agent's
  // (utils/references/agentSelections). None on the dashboard page.
  const agentEntry = dashboardOn ? null : agentSelectionOf(data.sharedSelections, NODE_VIEW);
  const agentEntryRef = React.useRef<AgentSelectionEntry | null>(agentEntry);
  agentEntryRef.current = agentEntry;
  // The change whose selection the view shows; the change a person's own
  // selection took the place of in this tab, until Show; and what the select
  // showed before the view showed an agent's, which it goes back to when
  // that is taken off.
  const agentShownRef = React.useRef<string | null>(null);
  const agentDismissedRef = React.useRef<string | null>(null);
  const agentBeforeRef = React.useRef<{ select: string; detail: any } | null>(null);
  // While the view puts an agent's selection in or takes it out, what its
  // select says is no person's.
  const agentApplyingRef = React.useRef(false);
  // How the view drawn last tells the flow what a select holds (`report`).
  const reportRef = React.useRef<
    ((select: string, declared: SelectType | undefined, value: any, agentChange?: string | null, drawnAgain?: boolean) => void) | null
  >(null);

  /** New rows in *view*: the brush made last in it, when it still holds one,
   * told again as a draw's, so its tags and a Data Pool read it on them. */
  const brushOverNewRows = (view: any) => {
    const [select, held] = newestSelect();
    if (held?.type !== VisInteractionType.INTERVAL || !isActiveSelect(held)) return;
    if (mountedRef.current && currentViewRef.current === view) reportRef.current?.(select, "interval", held.data, undefined, true);
  };

  const tellAgentStatus = (changeId: string, state: "shown" | "dismissed" | "gone", here: number | null) => {
    if (mountedRef.current) setAgentSelectionStatus(data.nodeId, NODE_VIEW, { changeId, state, here, kind: "chart" });
  };

  /** The chart's point select over *field*, and how its store holds what it picked. */
  const agentSelectOf = (field: string): { select: string; store: PointStore } | null => {
    if (lastSpecRef.current == null || vegaSpecRef.current == null) return null;
    for (const [select, type] of viewSelects(lastSpecRef.current, [])) {
      if (type !== "point") continue;
      const store = pointStoreOf(vegaSpecRef.current, select);
      if (store?.fields?.some((held) => held.field === field)) return { select, store };
    }
    return null;
  };

  /** The rows of the first input *view* draws that hold one of *entry*'s values, and how many values they hold. */
  const agentPicked = (view: any, entry: AgentSelectionEntry) => {
    const rows = objectRows(lastValuesRef.current);
    const drawn = drawnRows(view);
    const picked = rowsOfAgentSelection(entry, rows).filter((row) => drawn.size === 0 || drawn.has(row));
    return { picked, here: valuesHere(entry, rows, picked) };
  };

  /**
   * Sets *select*'s store in *view* to the rows *picked* of the first input
   * that the view draws, under the ids it gives them, as clicks on them would,
   * and tells the flow, marked *mark*, and as a draw's when it is one's
   * (*drawnAgain*).
   */
  const putSelection = async (
    view: any, select: string, store: PointStore, picked: number[], mark: string | null, drawnAgain = false,
  ) => {
    const ids = buildVgsidMap(view);
    if (ids.size > 0) vgsidToIndexRef.current = ids;
    const idOfRow = new Map<number, number>();
    for (const [id, row] of ids) idOfRow.set(row, id);
    const drawn = drawnRows(view);
    const rows = drawn.size > 0 ? picked.filter((row) => drawn.has(row)) : picked;
    const tuples = pointStoreTuples(store, rows, lastValuesRef.current, idOfRow);
    agentApplyingRef.current = true;
    try {
      await view.setState({ data: { [`${select}_store`]: tuples } }).runAsync();
    } finally {
      agentApplyingRef.current = false;
    }
    if (mountedRef.current && currentViewRef.current === view) reportRef.current?.(select, "point", view.signal(select), mark, drawnAgain);
  };

  /** The view cannot show *entry*: none of its point selects holds the entry's field. */
  const agentCannotShow = (entry: AgentSelectionEntry) => {
    agentShownRef.current = null;
    agentBeforeRef.current = null;
    tellAgentStatus(entry.changeId, "gone", null);
  };

  /**
   * Puts *entry*'s selection into *view*. What its select showed is kept when
   * the view showed no agent's selection, and the select goes back to it when
   * the agent's is taken off. *drawnAgain*: a draw puts back one this tab's
   * chart had shown.
   */
  const putAgentSelection = async (view: any, entry: AgentSelectionEntry, drawnAgain = false) => {
    const target = agentSelectOf(entry.field);
    if (!target) {
      if (agentShownRef.current !== null) await takeAgentSelectionOff(view);
      agentCannotShow(entry);
      return;
    }
    if (agentShownRef.current === null) {
      const held = interactionsRef.current[target.select];
      agentBeforeRef.current = { select: target.select, detail: held ? { ...held } : undefined };
    }
    agentShownRef.current = entry.changeId;
    agentDismissedRef.current = null;
    const { picked, here } = agentPicked(view, entry);
    await putSelection(view, target.select, target.store, picked, entry.changeId, drawnAgain);
    tellAgentStatus(entry.changeId, "shown", here);
  };

  /** Takes the agent's selection out of *view*: its select goes back to what it showed before. */
  const takeAgentSelectionOff = async (view: any) => {
    const before = agentBeforeRef.current;
    agentShownRef.current = null;
    agentBeforeRef.current = null;
    const store = before ? pointStoreOf(vegaSpecRef.current, before.select) : null;
    if (!before || !store) return;
    const picked = before.detail && isActiveSelect(before.detail)
      ? selectIndices(before.detail, objectRows(lastValuesRef.current))
      : [];
    await putSelection(view, before.select, store, picked, null);
  };

  /** A person's own selection took the agent's place in *view*, in this tab alone. */
  const personReplacesAgent = (view: any) => {
    const entry = agentEntryRef.current;
    agentDismissedRef.current = agentShownRef.current;
    agentShownRef.current = null;
    agentBeforeRef.current = null;
    if (entry) tellAgentStatus(entry.changeId, "dismissed", agentPicked(view, entry).here);
  };

  /** Brings *view* to the entry the dataflow holds now: its selection put in, or taken off. */
  const settleAgentSelection = async (view: any) => {
    const entry = agentEntryRef.current;
    if (entry === null) {
      agentDismissedRef.current = null;
      if (agentShownRef.current !== null) await takeAgentSelectionOff(view);
      setAgentSelectionStatus(data.nodeId, NODE_VIEW, null);
      return;
    }
    if (agentShownRef.current === entry.changeId || agentDismissedRef.current === entry.changeId) return;
    await putAgentSelection(view, entry);
  };

  /** New rows in *view*: the agent's selection it shows put in over them, and how many of its values they hold. */
  const agentOverNewRows = async (view: any) => {
    const entry = agentEntryRef.current;
    if (entry === null) return;
    if (agentDismissedRef.current === entry.changeId) {
      tellAgentStatus(entry.changeId, "dismissed", agentPicked(view, entry).here);
      return;
    }
    const target = agentShownRef.current === entry.changeId ? agentSelectOf(entry.field) : null;
    if (!target) return;
    const { picked, here } = agentPicked(view, entry);
    await putSelection(view, target.select, target.store, picked, entry.changeId, true);
    tellAgentStatus(entry.changeId, "shown", here);
  };

  const settleAgentRef = React.useRef(settleAgentSelection);
  settleAgentRef.current = settleAgentSelection;
  const putAgentRef = React.useRef(putAgentSelection);
  putAgentRef.current = putAgentSelection;

  // The entry put in, replaced or taken off as the dataflow's doc brings it,
  // in the view as it stands; a view still to be drawn takes it as it draws.
  const agentChangeId = agentEntry?.changeId ?? null;
  useEffect(() => {
    const view = currentViewRef.current;
    if (view == null || vegaSpecRef.current == null) return;
    settleAgentRef.current(view).catch(() => undefined);
  }, [agentChangeId]);

  // The badge's Show: the agent's selection back in this tab's view.
  useEffect(() => {
    const stop = onShowAgentSelection(data.nodeId, NODE_VIEW, () => {
      const view = currentViewRef.current;
      const entry = agentEntryRef.current;
      if (view == null || entry === null || agentShownRef.current === entry.changeId) return;
      agentDismissedRef.current = null;
      putAgentRef.current(view, entry).catch(() => undefined);
    });
    return () => {
      stop();
      setAgentSelectionStatus(data.nodeId, NODE_VIEW, null);
    };
  }, [data.nodeId]);

  /**
   * #884: what a draw does with the selection the tags on the chart hold, when
   * one holds any. A chart puts it back with its point select, on the rows of
   * its first input that hold the tags' ids, as clicks on them would. It
   * cannot when it declares no point select, or an interval one too (a tag
   * does not say which select made its ids, and a brush cannot be drawn again
   * from ids), when the select's tuples are not in a form put back here
   * (`pointStoreOf`), or when none of its rows holds an id: then "clear".
   */
  const tagSelectionOf = (
    specObj: any,
    vegaspec: unknown,
    values: any[],
  ): { select: string; store: PointStore; rows: number[]; values: any[] } | "clear" | null => {
    const tags = tagsOnView(flowNodesRef.current ?? [], data.nodeId).filter((tag) => selectionSize(tag) > 0);
    if (tags.length === 0) return null;
    const declared = [...viewSelects(specObj, []).entries()];
    if (declared.some(([, type]) => type === "interval")) return "clear";
    const rows = rowsHeldBy(tags, objectRows(values));
    if (rows.length === 0) return "clear";
    for (const [select, type] of declared) {
      if (type !== "point") continue;
      const store = pointStoreOf(vegaspec, select);
      if (store) return { select, store, rows, values };
    }
    return "clear";
  };

  // The rows of the first input *view* draws a mark for. None when its marks
  // carry no row, as aggregates do.
  const drawnRows = (view: any): Set<number> => {
    const rows = new Set<number>();
    const traverse = (node: any) => {
      if (!node?.items) return;
      for (const item of node.items) {
        if (item.datum?.__row_index__ !== undefined && (item.datum.__input__ ?? 0) === 0) rows.add(item.datum.__row_index__);
        traverse(item);
      }
    };
    try { traverse(view.scenegraph().root); } catch (_) {}
    return rows;
  };

  /**
   * Sets the store of *restore*'s select, in *view* after its first run, to the
   * rows it names that the view draws, under the ids that view gives them;
   * says whether it picked any. A row the view draws no mark for, one its
   * transforms leave out, would be selected nowhere on the chart. A chart whose
   * marks are aggregates names no row, and takes every row.
   */
  const setStoreFromTags = async (
    view: any,
    restore: { select: string; store: PointStore; rows: number[]; values: any[] },
  ): Promise<boolean> => {
    const ids = buildVgsidMap(view);
    // The select reports the new view's ids, the moment it is told.
    if (ids.size > 0) vgsidToIndexRef.current = ids;
    const idOfRow = new Map<number, number>();
    for (const [id, row] of ids) idOfRow.set(row, id);
    const drawn = drawnRows(view);
    const rows = drawn.size > 0 ? restore.rows.filter((row) => drawn.has(row)) : restore.rows;
    const tuples = pointStoreTuples(restore.store, rows, restore.values, idOfRow);
    if (tuples.length === 0) return false;
    await view.setState({ data: { [`${restore.select}_store`]: tuples } }).runAsync();
    return true;
  };
  /**
   * Compiles *spec* and draws it. The compile is recorded in the node's
   * provenance, its code being the spec, and hands the node's input on as its
   * output, unless *how* says otherwise for this draw. With `keepsSelection`, a
   * selection made in the chart is put back in the new view and the flow goes
   * on holding it. A chart reading `inputs` is drawn again that way when a
   * scenario box is renamed or recolored (adapters/node/vegaBehavior), with no
   * version and no hand-off. Without it, the selection the chart's selection
   * tags hold is put back, or the tags are emptied (#884, `tagSelectionOf`).
   */
  const handleCompileGrammar = async (
    spec: string,
    how: { recordsProvenance?: boolean; forwardsInput?: boolean; keepsSelection?: boolean } = {},
  ): Promise<RenderCounts> => {
    let startTime = formatDate(new Date());

    const counts = await compileGrammar(JSON.parse(spec), {
      forwardsInput: how.forwardsInput ?? true,
      keepsSelection: how.keepsSelection ?? false,
    });

    // END COMPILE GRAMMAR
    let endTime = formatDate(new Date());

    if (how.recordsProvenance ?? true) {
      // A chart hands on the table it read, so it returned the kind it read.
      // The input names that kind by one `dataType`.
      const typesInput = data.input?.dataType;

      nodeExecProv(
        startTime,
        endTime,
        workflowNameRef.current,
        data.nodeId,
        mapTypes(typesInput),
        mapTypes(typesInput),
        code
      );
    }

    // dev/136: the counts travel to the behavior, which decides whether this
    // was a render or an empty panel under a green badge.
    return counts;
  };

  const compileGrammar = async (
    specObj: any,
    how: { forwardsInput: boolean; keepsSelection: boolean } = { forwardsInput: true, keepsSelection: false },
  ) => {
    // Prepare before the spec is handed to vega-lite: resolving geometry can
    // inject `encoding.shape` and `projection` into `specObj`, and coerces the
    // row values those encodings will read.
    lastSpecRef.current = specObj;
    authoredSpecRef.current = JSON.stringify(specObj);
    filteredBrushesRef.current = brushesInFilteredPlots(specObj);
    const forOthers = selectsForOthers(specObj);
    const prepared = await prepareVegaInputs(data.input, specObj, inputLabelsRef.current);
    setEmptyState(prepared);
    const values = prepared.datasets[0]?.values ?? [];
    lastValuesRef.current = values;
    keepInputFlags(values);
    heldDatasetsRef.current = prepared.datasets;
    heldInputRef.current = data.input;
    // What arrived is the rows of the inputs the spec draws, which a spec that
    // reads `inputs` does of every one, named by their scenarios.
    const { rows: judged, counts: ofInputs } = rowsDrawn(prepared, specObj);
    const rowsIn = Array.isArray(judged) ? judged.length : undefined;
    // dev/137: judged over the fields the input carries; see vegaUsableRows.
    const { usableRows, usableFields } = usableCounts(judged, specObj);

    if (prepared.emptyReason != null) {
      // Nothing was injected and there is nothing sensible to draw. Compiling
      // anyway would replace the explanation with a blank canvas -- a geoshape
      // with no shape encoding still builds a projection, fits it to the raw
      // row array and renders NaN paths, silently.
      //
      // dev/136: still counts, and `drawn: 0` is the truth -- the badge must
      // not read green over the explanation this just put on the node, and
      // the verdict carries that same explanation. A refused input type is
      // the upstream's to fix, and its sentence says which type it was, as the
      // Autark node's refusal does.
      return {
        ...ofInputs, rowsIn, drawn: 0, usableRows, usableFields, explanation: prepared.detail,
        ...(prepared.emptyReason === "input-type-rejected" ? { inputProblem: prepared.detail } : {}),
      };
    }

    // Each input as the dataset its name says (`input_0`, `input_1`, ...): one
    // input as the spec's data, several as named datasets (utils/vegaInput).
    datasetViewRef.current = injectInputs(specObj, prepared.datasets);
    // Multi-view specs keep their authored size (vega-lite discards a
    // "container" injection there anyway) and the output pane scrolls; unit
    // and layer specs fill the node, unless the author sized them (#202).
    applyContainerSizing(specObj);
    sizedSpecRef.current = specObj;
    growsWithSelectionRef.current = !fitsItsContainer(specObj) && showsSelectedRows(specObj);

    let vegaspec = lite.compile(specObj).spec;
    vegaSpecRef.current = vegaspec;
    // A brush stays on its data while its axis moves, and says nothing then.
    const brushes = holdBrushes(vega, vegaspec);

    // vega replaces the container's contents, but the marker attribute is ours
    // and would otherwise outlive the message it described.
    clearEmptyState(document.getElementById("vega" + data.nodeId));
    hasRunRef.current = true;

    // A draw that keeps the chart's selections (keepsSelection) puts them back
    // in the view it builds: their state in the view it replaces, and the rows
    // that view's ids name.
    const carried = how.keepsSelection ? carriedSelections(currentViewRef.current, specObj, brushes) : null;
    const idsBefore = vgsidToIndexRef.current;
    // Any other draw builds a view that shows no selection. The agent's
    // selection the dataflow holds for the chart goes back in it, by the point
    // select over the entry's field, unless a person's own selection took its
    // place in this tab; else the selection the tags on the chart hold goes
    // back in it, or the tags are emptied (#884).
    const agentAtDraw = how.keepsSelection ? null : agentEntryRef.current;
    const agentTaken = agentAtDraw !== null && agentDismissedRef.current !== agentAtDraw.changeId ? agentAtDraw : null;
    const agentTarget = agentTaken ? agentSelectOf(agentTaken.field) : null;
    if (agentTaken && !agentTarget) agentCannotShow(agentTaken);
    if (!how.keepsSelection && agentAtDraw === null) {
      agentShownRef.current = null;
      agentBeforeRef.current = null;
    }
    const fromTags = how.keepsSelection || agentTarget ? null : tagSelectionOf(specObj, vegaspec, values);
    const restore = fromTags === "clear" ? null : fromTags;

    let view = new vega.View(vega.parse(vegaspec), dashboardOn ? offlineViewOptionsOnce() : undefined)
      .logLevel(vega.Warn) // set view logging level
      .renderer("canvas")
      // A mark's tooltip in the Curio tooltip, not the browser's title.
      .tooltip(vegaTooltipHandler)
      .initialize("#vega" + data.nodeId)
      .hover();
    // And the nearest mark's, near a line Vega answers only at its points.
    reachVegaTooltips(view);
    // Emptied once there is a view that shows none of it: a spec vega cannot
    // parse leaves them as they were. A selection the spec starts with writes
    // them instead, once it is on the chart (`tellStart`).
    const starting = startingSelects(specObj);
    if (fromTags === "clear" && starting.size === 0) clearTags();

    // React Flow's zoom scales the canvas with a CSS transform; vega maps a
    // pointer through that scale itself, so its events stay as the browser
    // sent them.
    const vegaEl = document.getElementById("vega" + data.nodeId);
    const vegaCanvas = vegaEl?.querySelector('canvas') as HTMLCanvasElement | null;
    if (vegaCanvas) {
      // The canvas is inline, so it sits on a line of text whose descender
      // space overflows a pane the chart exactly fills, and brings the
      // scrollbars back. As a block it fits, as autk-plot's SVG does.
      vegaCanvas.style.display = 'block';
      vegaCanvas.style.margin = '0 auto';
    }

    // The selections go back once the new view has numbered its rows, on its
    // first run, which also builds the scopes of its views. Until that run has
    // ended, late in a chart that loads a file, and they are back, what the
    // view says of its selects is no person's: the selection it starts on,
    // then the one put back. Neither is passed on. A carried selection is the
    // one the flow already holds; one put back from the tags, and one the spec
    // starts with, are told to the flow once they are on the chart (below).
    let settling = true;
    let restored = false;
    // What the spec starts with, told as the draw's.
    const tellStart = () => {
      if (starting.size === 0 || !mountedRef.current || currentViewRef.current !== view) return;
      const shown = heard
        .map(([select, declared]) => ({ select, declared, held: starting.has(select) ? heldOf(view.signal(select)) : {} }))
        .filter(({ held }) => Object.keys(held).length > 0);
      if (shown.length === 0 && fromTags === "clear") clearTags();
      for (const { select, declared, held } of shown) report(select, declared, held, undefined, true);
    };
    const firstRun: Promise<unknown> = (carried
      ? view
          .runAsync()
          .then(() => brushes.putBack(view, withMovedIds(carried, idsBefore, buildVgsidMap(view))))
      : agentTaken && agentTarget
        ? view
            .runAsync()
            .then(tellStart)
            .then(() => putAgentSelection(view, agentTaken, agentChangeWasShown(data.nodeId, NODE_VIEW, agentTaken.changeId)))
      : restore
        ? view
            .runAsync()
            .then(() => setStoreFromTags(view, restore))
            .then((done: boolean) => {
              restored = done;
            })
        : view.runAsync().then(tellStart)
    ).finally(() => {
      settling = false;
    });

    // dev/136: the same chain, with its result kept — the marks can only be
    // counted once the first render has finished, and the caller needs that
    // count to tell a drawn chart from an empty one.
    const rendered: Promise<number | undefined> = firstRun.then(() => {
      drawnViewsRef.current.add(view);
      const container = document.getElementById("vega" + data.nodeId);
      const parentContainer = container?.parentElement;
      if (parentContainer) {
        const hasBindings = container.querySelector(".vega-bind") !== null;
        parentContainer.style.paddingBottom = hasBindings ? "25px" : "";
      }
      // Canvas pixel dimensions are fixed at initialization time. If the node
      // hasn't finished layout by then the coordinates will be wrong. Resize
      // after the first render so the canvas matches the actual container size
      // before the user can interact. A tall chart's scrollbar only appears
      // with that first draw, so the width is read again here (#496).
      refitToContainer(view, container, specObj);
      return view.resize().runAsync();
    }).then(() => (
      // A fit from the mount's size can leave the plot laid out for other axis
      // labels than it draws: settled before the marks are counted, so the
      // node says it drew once the layout holds.
      settleView(view, specObj)
    )).then(() => {
      const map = buildVgsidMap(view);
      if (map.size > 0) vgsidToIndexRef.current = map;
      applyDirectSelection(view);
      // The selection that came back while the chart drew.
      takeSelection();
      return countDrawnMarks(view);
    }).catch(() => undefined);   // could not count: no claim (dev/136)

    setCurrentView(view);

    // What the select *select* holds now, *value* (its top-level signal's
    // value), told to the flow: as a click, a hover or a brush in the chart
    // tells it, and as one the chart holds with nobody selecting is told, put
    // back from the tags (#884) among them. The one at priority 1 is the
    // chart's selection: the select that changed or, when it holds none now,
    // the newest that stands (`standingRef`). It takes the marks: a draw's
    // (*drawnAgain*), an agent's, whose selection was put in or taken off
    // (*agentChange*, utils/references/agentSelections), and the others', of a
    // select the chart leaves to the views linked to it (`selectsForOthers`).
    // Any other select that holds an agent's keeps that mark. A select that
    // held none and names no row now, as a click or a hover by row on a bar
    // that counts rows, tells nothing.
    const report = (select: string, declared: SelectType | undefined, value: any, agentChange?: string | null, drawnAgain = false) => {
      const before: Record<string, any> = interactionsRef.current;
      const held = heldOf(value);
      let detail: SelectDetail;
      if (Object.keys(held).length === 0) {
        // no interaction
        const type = before[select]?.type ?? VisInteractionType.UNDETERMINED;
        detail = { type, data: type === VisInteractionType.INTERVAL ? {} : [] };
      } else if (isPointSelection(declared, held)) {
        // point/hover: the rows vega's tuple ids name, or the values a
        // select over fields picked, which every reader matches its own
        // rows against (#847)
        const rows = (ids: Iterable<number>) =>
          Array.from(ids, (id) => vgsidToIndexRef.current.get(id)).filter((index): index is number => index !== undefined);
        detail = { type: VisInteractionType.POINT, data: "_vgsid_" in held ? rows(held._vgsid_) : pointValues(held) };
      } else {
        // interval
        detail = { type: VisInteractionType.INTERVAL, data: held };
      }
      const holds = isActiveSelect(detail);
      if (!holds && !isActiveSelect(before[select]) && agentChange === undefined && !drawnAgain) return;
      // One left to the others, as a zoom, never stands, nor does one for being told by a draw.
      const stands = holds && !forOthers.has(select);
      if (typeof agentChange === "string") standingRef.current = [];
      else if (!holds || !drawnAgain) {
        standingRef.current = [...standingRef.current.filter((name) => name !== select), ...(stands ? [select] : [])];
      }
      const newest = holds && !stands ? select : standingRef.current.at(-1) ?? select;
      const all: Record<string, any> = {};
      for (const [key, { type, data: kept, [AGENT_CHANGE]: mark }] of Object.entries(before)) {
        all[key] = { type, data: kept, priority: 0, source: NodeType.VIS_VEGA, ...(typeof mark === "string" ? { [AGENT_CHANGE]: mark } : {}) };
      }
      all[select] = { ...detail, priority: 0, source: NodeType.VIS_VEGA };
      all[newest] = {
        ...all[newest],
        priority: 1,
        ...(agentChange === undefined ? {} : { [AGENT_CHANGE]: agentChange }),
        ...(drawnAgain ? { [DRAWN_AGAIN]: true } : {}),
        ...(forOthers.has(newest) ? { [FOR_OTHERS]: true } : {}),
      };
      setInteractions(all);
    };
    reportRef.current = report;

    // A listener on each select's top-level signal, `<name>`, which holds its
    // selection, whatever the name and wherever the spec declares it (#846).
    const selects = viewSelects(specObj, Object.keys(view.getState().signals ?? {}));
    const heard: Array<[string, SelectType | undefined]> = [];
    for (const [select, declared] of selects) {
      try {
        view.addSignalListener(select, (_name: any, value: any) => {
          // A drag can go on in a view another has taken the place of: the
          // chart no longer shows it.
          if (currentViewRef.current !== view) return;
          // A brush its axis took off, showing none of its categories: told
          // also as it is put back, since the flow still holds it.
          const tookOff = brushes.tookOff(select);
          if ((settling && !(carried && tookOff)) || agentApplyingRef.current) return;
          // A person's own selection in the select the agent's is in takes
          // its place in this tab alone, until the badge's Show.
          if (agentShownRef.current !== null && agentBeforeRef.current?.select === select) personReplacesAgent(view);
          report(select, declared, value, undefined, tookOff);
        });
      } catch {
        // vega throws for a name that is not one of the view's top-level
        // signals, as a `<name>_modify` signal no select made can give.
        continue;
      }
      heard.push([select, declared]);
    }
    // The new view's selects start empty, and what a select its spec no longer
    // declares held is gone. Put back in the view, a selection stays as the
    // flow holds it.
    if (!carried && (heard.length > 0 || Object.keys(interactionsRef.current).length > 0)) {
      outdateReport(interactionsRef.current);
      standingRef.current = [];
      setInteractions(Object.fromEntries(heard.map(([select]) => [select, {
        type: VisInteractionType.UNDETERMINED,
        data: [],
        source: NodeType.VIS_VEGA,
      }])));
    }

    // #884: the selection put back from the tags, once it is back, told to the
    // flow as clicks on its rows would tell it. The tags are written again from
    // what the chart shows, which marks no node stale while they hold the same
    // ids, and a Data Pool linked to the chart sees it too. When the view draws
    // none of those rows, its selects are told empty, as its first run would
    // have told them, and the tags are emptied.
    if (restore) {
      void firstRun
        .then(() => {
          if (!mountedRef.current) return;
          if (!restored) {
            for (const [select, declared] of heard) report(select, declared, {}, undefined, true);
            clearTags();
          }
          tellStart();
          if (restored && heard.some(([select]) => select === restore.select)) {
            report(restore.select, "point", view.signal(restore.select), undefined, true);
          }
        })
        .catch(() => undefined);
    }

    // replicating input to the output
    if (how.forwardsInput) data.outputCallback(data.nodeId, data.input);

    // dev/136: what this render actually amounted to. Awaited last, so the
    // listeners above are attached exactly when they were before.
    // dev/137: plus what the DATA held in the fields this document plots.
    return { ...ofInputs, rowsIn, drawn: await rendered, usableRows, usableFields };
  };



  return { handleCompileGrammar, emptyReason, emptyDetail };
};

