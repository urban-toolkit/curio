import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import type { HandleDef, NodeBehaviorData, NodeBehaviorResult, UseNodeStateReturn } from '../../registry/types';
import type { NodeOutput } from '../../hook/useNodeState';
import { detectWebGpuSupport, reprobeWebGpuSupport } from '../../utils/webgpuSupport';
import { useToastContext } from '../../providers/ToastProvider';
import { VisInteractionType, NodeType } from '../../constants';
import { useGrammarInputState } from '../../hook/useGrammarInputState';
import { useStarterSpec } from '../../hook/useStarterSpec';
import { opensWithPackageStarter } from '../../registry/packageStarter';
import { autkStarterText } from '../../utils/autkDefaultSpec';
import { useFlowContext } from '../../providers/FlowProvider';
import type { TagRead } from '../../providers/flow/flowContextTypes';
import type { OutputOptions } from '../../providers/flow/flowTypes';
import { useProvenanceContext } from '../../providers/ProvenanceProvider';
import { formatDate, mapTypes } from '../../utils/formatters';
import { resolveGrammarEmptyReason, type NodeEmptyReason } from '../../utils/nodeEmptyState';
import { clearEmptyState, writeEmptyState } from '../../utils/writeEmptyState';
import { isEmptySpecBuffer } from '../../utils/starterSpec';
import { backendUrl } from '../../utils/backendUrl';
import { RenderCounts, emptyRenderKind, partialRenderNote, renderOutcome } from '../../utils/renderOutcome';
import { coordinateFormatOf } from '../../utils/geoCrs';
import { snapSourceToGrid } from '../../utils/geoPrecision';
import { fitPlotToPane } from '../../utils/autkPlotSizing';
import { UNREPORTED_MESSAGE, describeError, runAndAlwaysSettle } from './autkRunSettlement';
import { withExtensionRetry } from './duckdbExtensionRetry';
import { RunCancelled, isRunCancelled, newAutkDb, runDatabase } from './autkDbClose';
import { awaitMapDevice } from './autkMapDevice';
import {
    AutkSpecKind, autkOnlyDrawsItsInput, autkOnlyDrawsItsInputString, classifyAutkSpec, classifyAutkSpecString,
} from '../../utils/autkSpecKind';
import {
    autkKeyProblem, autkMapTiles, autkMapTilesOnly, autkRasterPassProblem, autkViewProblem, withLayersFound, withoutEmptyIds,
} from '../../contracts/autkGrammar';
import {
    autkReadsInput, autkSourcesFrom, byTheirCircles, documentTableRefs, drawnLayersUnread, drawnRows, heightUses, heightsAtUse, inItsTablesWorkspace, inputRow, keyValues,
    layersOfInput, loadableSource, madeTables, namedByItsLayers, noPassRuns, ownTableNames, passKind, passesAtHand, readAutkCircles, readAutkInput, rowsAsGiven,
    selectFieldsOf, selectFieldsProblem, sunsAlone, tableKeyOf, tablePositions, tablesToLoad, tripsForMaps, withInputNames,
    withoutInputRow, withReadableHeights, writtenTables,
    type LoadOrder,
    type PreparedAutkInput,
} from '../../utils/autkInput';
import { type GrammarInput } from '../../utils/grammarInput';
import { mapTiledFrames, readerForDraws } from '../../utils/mapTiledInputs';
import { featureRows, matchSelections, type IncomingSelection } from '../../utils/selectionMatch';
import { EDIT_SELECTION, type SentSelection } from '../../utils/editFeatures/mapEditSelection';
import {
    AGENT_CHANGE,
    NODE_VIEW,
    agentChangeWasShown,
    agentSelectionAwaited,
    agentSelectionEntries,
    agentSelectionStatus,
    onShowAgentSelection,
    rowsOfAgentSelection,
    setAgentSelectionStatus,
    valuesHere,
    type AgentSelectionEntry,
} from '../../utils/references/agentSelections';
import { AUTK_SELECTION, autkSelectionKey, byAutkLayer, type AutkSelect } from '../../utils/autkSelects';
import { DRAWN_AGAIN, SELECTION_ID_CAP, tagsOnView } from '../../utils/references/selectionTags';
import { isTileSelect } from '../../utils/references/tileSelections';
import { provideViewRows } from '../../utils/references/viewSelections';
import { providePicture } from '../../utils/viewPictures';
import { inputReferenceInner, missingLayerMessage, referenceText, withChipPlaceholders } from '../../utils/references/codeReferences';
import { echoedCircles, isSelectionEcho, selectionEchoSource } from '../../utils/selectionEcho';
import {
    SANDBOX_BACKEND_URL_TOKEN,
    autkTableKey,
    autkUsesWorkspaces,
    autkWorkspaceOf,
    compileDataSpecToAutkDbJs,
    loadedSources,
    osmElementTables,
    requestedLayerTables,
    resolveDataSourceUrls as resolveDataSourceUrlsWithBase,
    sectionChangedTables,
    sectionInputTables,
    sectionTablesHandedOn,
    sourcesAfterPasses,
    workspaceCrsOf,
    writesAfter,
} from './autkDataCompile';
import {
    asHandedFromTheRun, computeFailedMessage, computeFailure, handOnOutput, handOnTables, handsOnItsInput, heldTables,
    inputTablesOf, readBackAfterCompute,
    withRows, workspaceCrs,
    type HandOnTable, type StoredHandOn,
} from './autkHandOn';
import { executionInputRef, storedInputRef, tabsAlone } from '../../utils/flowOutputRef';
import { circlesIn, wiredInputSlots } from '../../utils/inputSlots';
import { restoredLine } from '../../utils/restoredOutputs';
import { attachMapPressGuard } from './autkMapPressGuard';
import {
    countedItem, describeAutkRun, emptyStateWords, featureCount, hasFeatures, totalCount,
} from './autkRunDescriptions';
import {
    RASTER_TABLE, loadSpecLayers, loadedRows, materializeBackendLayers, runDataInBackend, toPoolOutput,
    type AutkLayer,
} from './autkLayerMaterialize';
import {
    colorRasters, isCurioRasterSource, rasterSourceOf, resolveRasterInputs,
    withLayersOverRasters, withOpaqueRasters, withRasterSources, type CurioRasterSource,
} from './autkRasters';
import { applyComputeBlocks } from './autkComputeBlocks';
import { checkedPasses } from './autkComputeScopes';
import { lensesAtHand, lensesLeft, lensKeys, putLensesBack, type LensesLeft } from './autkMapLens';
import {
    attachSpecCameras, frameMaps, keepMapViews, mapViews, showFramedViews, showsTilesIn, sizedOffCanvas, sizeMapsToCanvas, type MapView,
} from './autkMapView';
import { NO_TILES, tilesForRun } from './autkMapTileLinks';
import { areaLines, countedLoads, loadedAlone, rowsNoMapDraws, workspacesForPlaces } from './autkPlaces';
import { basemapsDrawn, countedWithBasemaps, keepTilesOpen, runWithTiles, tilesSettled } from './autkMapTiles';
import { sayingWhatIsTooLarge, whyDatabase } from './autkDrawnDirectly';
import { hasCorner, LayersInMemory } from './autkLayersInMemory';
import { destroyFailedGrammar, grammarMaps, mapPicture, mapsShown, plotPicture, runShown, trackMaps } from './autkMapDrawing';
import {
    holdInPlace, layOutPanes, lightViews, linksAtHand, litKey, mapEntries, mapIndexOf, mapLayerRefs, pickLayerOf, plotEntries,
    plotEntryOf, plotKey, receivedByView, showSheet, unnamedLandsOn, unseenSheet, viewElementId, viewTargets, workspaceOfLayer,
    type DrawnView, type LaidOutViews, type LitView, type ViewPanes,
} from './autkViews';
import { viewDots } from './handleHelpers';
import { documentViews, viewDotIds } from '../../utils/autkDocumentViews';
import { interactionHandleView, isInteractionEdge } from '../../contracts/interactionEdges';
import type { ViewArrangement } from '@urban-toolkit/autk-grammar';
import { askedQuietly } from '../../services/runs/dashboardRunSteps';
import { leaveEditMap, mapSession, onMapSession, registerEditMap } from '../../utils/editFeatures/mapEditBus';
import {
    drawnFeatureAt, drawnTablesOf, featurePositions, handedFeaturesOf, highlightedLayerOf, layerIdFor, mapDrawingOf, mapLayerOf,
    mapStateOf, mapsWithoutMarks, markLayersOf, markRefsOf, nothingDrawnOf, pickedRef, pickOn, restoreMapLayers, showForEdits,
    snapshotBeforeSolo, snapshotMapLayers, tilesPickedOn, type DrawnTables, type EditsView, type HandedFeature, type MapDrawing,
    type MapLayerState, type MapTableState, type MarkLayer,
} from './autkMapState';
import {
    agentTilesOn, emptiedSelect, selectsAfterDraw, tileMapsOf, tileReadsHeld, tileReadsKept, tilesBounds, tilesLit,
    tilesPutBack, tilesTold, type AgentTiles, type TileMap,
} from './autkTileSelection';
import {
    drawnInput, editFeedsOf, editedMapView, fedByInteraction, feedsVersion, newLayerTables, type EditFeed,
} from '../../utils/editFeatures/mapEditsPreview';
import { codeEditRevision, subscribeToCodeEdits } from '../../utils/references/codeEdits';
import MapEditPointer from '../../components/editFeatures/MapEditPointer';

/** What a map no Map Editor node feeds listens to for code edits: nothing. */
const NO_CODE_EDITS = () => () => {};
const NO_REVISION = () => 0;
/** How long a map drawn again for an edit waits for the map tiles it needs before it takes the place of the one on the page. */
const REDRAWN_TILES_WITHIN_MS = 2_000;

/** A selection the node receives (`data.interactions`, providers/flow/flowTypes `IInteraction`). */
type Received = IncomingSelection & { nodeId?: string; toView?: string; byItself?: boolean; exceptOn?: Array<string | undefined> };
const NONE_RECEIVED: readonly Received[] = [];

/**
 * What each Autark node's map draws and lights now, and where the camera of
 * each map it drew stands, by node id (autkMapState `mapStateOf`,
 * `drawnFeatureAt`; autkMapView `mapViews`).
 */
const mapStateReaders = new Map<string, {
    state: (view?: string | number) => Promise<Record<string, MapTableState> | null>;
    featureAt: (table: string, position: number, view?: string | number) => Promise<Record<string, unknown> | null>;
    views: () => Array<MapView | null>;
    showFramed: () => () => void;
    drawing: (view?: string | number) => MapDrawing | null;
    tourEnded: (view?: string | number) => Promise<boolean>;
    handed: (table: string, view?: string | number) => Promise<HandedFeature[] | null>;
}>();
/** What turns each node's maps back by their cameras, while they show their framed views. */
const turnBack = new Map<string, () => void>();
// The e2e tests read what a map draws and lights through them
// (test_frontend/test_autark_positions_e2e.py), and its camera
// (test_frontend/test_autark_camera_e2e.py); the map framing check (#773)
// shows a map its camera turns at its framed view, then turns it back
// (test_frontend/utils/node_drawings.py, autark_map_framing).
if (typeof window !== 'undefined') {
    // A map of a node of several is named by *view*: its key, the map's `id`,
    // else its index (autkViews `mapIndexOf`); without one, the first map.
    (window as any).__curio_mapState = (nodeId: string, view?: string | number) =>
        mapStateReaders.get(nodeId)?.state(view) ?? null;
    (window as any).__curio_mapFeatureAt = (nodeId: string, table: string, position: number, view?: string | number) =>
        mapStateReaders.get(nodeId)?.featureAt(table, position, view) ?? null;
    (window as any).__curio_mapViews = (nodeId: string) => mapStateReaders.get(nodeId)?.views() ?? null;
    // What a map draws of the keys of its map and its layers (autkMapState
    // `mapDrawingOf`), and, once its camera tour ends, true: false when it
    // plays none (test_frontend/test_autark_map_keys_e2e.py).
    (window as any).__curio_mapDrawing = (nodeId: string, view?: string | number) =>
        mapStateReaders.get(nodeId)?.drawing(view) ?? null;
    (window as any).__curio_mapTourEnded = (nodeId: string, view?: string | number) =>
        mapStateReaders.get(nodeId)?.tourEnded(view) ?? Promise.resolve(false);
    // The features of a table the grammar handed its map's autk-map, each
    // with its input row and the keys of a building's top it holds
    // (autkMapState `handedFeaturesOf`;
    // test_frontend/test_autark_buildings_zero_height_e2e.py).
    (window as any).__curio_mapHanded = (nodeId: string, table: string, view?: string | number) =>
        mapStateReaders.get(nodeId)?.handed(table, view) ?? Promise.resolve(null);
    (window as any).__curio_showMapsFramed = (nodeId: string, framed: boolean): boolean => {
        turnBack.get(nodeId)?.();
        turnBack.delete(nodeId);
        const reader = mapStateReaders.get(nodeId);
        if (!reader) return false;
        if (framed) turnBack.set(nodeId, reader.showFramed());
        return true;
    };
}

/**
 * The key the select of *view* (none: the node's first map, where a Map
 * Editor node picks) is sent under: `autk_selection` for a node of one view,
 * else the view's own, by its `id`, else by its place among the views of
 * *panes*, the panes of the document the grammar drew (utils/autkSelects,
 * which keeps the two forms apart).
 */
function selectionKeyOf(panes: ViewPanes | null, view: Pick<DrawnView, 'kind' | 'index'> | null | undefined): string {
    const all = panes ?? [];
    if (all.length <= 1) return AUTK_SELECTION;
    const where = view ?? { kind: 'map' as const, index: 0 };
    const at = Math.max(all.findIndex((pane) => pane.kind === where.kind && pane.index === where.index), 0);
    const id = all[at].id;
    return autkSelectionKey(typeof id === 'string' && id !== '' ? id : at);
}

/**
 * Whether *select* holds a selection: a pick or a brush of rows, of key values
 * or of map tiles, or only how many it picks (`count`), when they are too many
 * to name.
 */
function holdsSelection(select: AutkSelect | undefined): boolean {
    return (select?.count ?? 0) > 0 || (Array.isArray(select?.data) && select!.data.length > 0);
}

/**
 * The layer a document's selections come from when they name none: its map's
 * pickable layer (or its first), else its plot's. The same layers a pick and a
 * plot brush report below.
 */
function selectionLayerOf(spec: any): string | undefined {
    for (const map of mapEntries(spec)) {
        const layer = pickLayerOf(map);
        if (typeof layer === 'string') return layer;
    }
    return plotEntries(spec).find((p) => typeof p?.dataRef === 'string')?.dataRef;
}

/**
 * Whether a node that draws handed its run *table*, a table it holds, with
 * each building with no height at the default (utils/autkInput
 * `heightsAtUse`, by where the document uses it, *uses*): a pass's result over
 * it read that default.
 */
function handedWithDefaults(table: HandOnTable, uses: ReturnType<typeof heightUses>): boolean {
    const source = {
        type: 'geojson',
        geojsonObject: table.geojson,
        outputTableName: table.name,
        ...(table.type ? { layerType: table.type } : {}),
        ...(table.workspace ? { workspace: table.workspace } : {}),
    };
    return heightsAtUse(source, uses).geojsonObject !== table.geojson;
}

/** autk-grammar's module, as a run loads it. */
type GrammarModule = typeof import('@urban-toolkit/autk-grammar');

/** What the checks a run makes of its document before it lets its node's last maps go found (`checkDocument`). */
type CheckedDocument = {
    /** The document as written, once it parsed. */
    written?: any;
    /**
     * Why this browser cannot run Autark, once the checks asked it: null when
     * it can, or when the document needs no WebGPU; none when the checks
     * ended before they asked.
     */
    gpuBlocked?: string | null;
    /**
     * What the checks refused the document for, in their words, and how the
     * person is told: by the node's error alone (`node`), with a toast too
     * (`toast`), or with the node's WebGPU notice (`gpu`).
     */
    refusal?: { message: string; told: 'node' | 'toast' | 'gpu' };
    /** What a check threw, which fails the run as a failure no check names. */
    failed?: { error: unknown };
    /** The document the run draws: a list of one map or one plot is that view. */
    spec?: any;
    /** autk-grammar, loaded for a document that draws a map or a plot. */
    grammarModule?: GrammarModule | null;
    /** Each view's pane, as autk-grammar arranges the document's views. */
    arrangement?: ViewArrangement | null;
};

/**
 * The checks a run makes of the document *specString* before it lets its
 * node's last maps go (runGrammar), in its order: that the document is JSON,
 * that autk-grammar takes its views and that the node runs its keys
 * (contracts/autkGrammar `autkViewProblem`, `autkKeyProblem`), that
 * autk-grammar takes its phases, by which it splits its sources after compute
 * (`dataPhases`), that this browser runs WebGPU when the document draws or
 * computes (utils/webgpuSupport, which asks once per page while the answer
 * is yes), and that autk-grammar arranges its views (`arrangeViews`).
 * It changes nothing: the run tells the person what it found, and the queue
 * of the node's runs asks whether a document waiting there will draw
 * (drawGrammar). It never rejects: what a check throws comes back as
 * `failed`, which fails the run as the throw did, and which the queue
 * counts as a refusal.
 */
async function checkDocument(specString: unknown): Promise<CheckedDocument> {
    let written: any;
    try {
        written = typeof specString === 'string' ? JSON.parse(specString) : { ...(specString as any) };
    } catch {
        return { refusal: { message: 'Invalid JSON grammar spec.', told: 'node' } };
    }
    let gpuBlocked: string | null | undefined;
    try {
        // Views autk-grammar refuses (an id two views share, two plots known
        // by one name, a link that names no view or layer) are refused before
        // anything runs, in the grammar's words, which the agents' document
        // check says too (contracts/autkGrammar autkViewProblem).
        const viewProblem = autkViewProblem(written);
        if (viewProblem) return { written, refusal: { message: viewProblem, told: 'toast' } };
        // A key autk-grammar 5 renamed, or one a node does not run yet, is
        // refused the same way, naming the key and where it is written.
        const unrunKey = autkKeyProblem(written);
        if (unrunKey) return { written, refusal: { message: unrunKey, told: 'toast' } };
        // A document with sources after compute is split by the grammar's
        // own phases (`dataPhases`) before anything runs, which refuse an
        // `after` other than 'compute' and a source after compute that reads
        // a table a pass writes without `writeBack`, in the grammar's words.
        if (writesAfter(written?.data)) {
            try {
                const { dataPhases } = await import('@urban-toolkit/autk-grammar');
                dataPhases(written);
            } catch (err) {
                return { written, refusal: { message: describeError(err), told: 'toast' } };
            }
        }
        // A column of ids left empty names none, and a list of one map or one plot is that view.
        let spec = withoutEmptyIds(written);
        for (const view of ['map', 'plot'] as const) {
            if (Array.isArray(spec?.[view]) && spec[view].length === 1) {
                spec = { ...spec, [view]: spec[view][0] };
            }
        }
        // Ask whether this browser can run Autark at all, BEFORE any canvas or
        // DOM work (#201). Upstream of the dynamic import, the compute path and
        // the canvas creation, so a refusal leaves no orphaned canvas and no
        // window listeners behind. The library swallows its own init failure and
        // only throws much later, inside `createShaders()`, where the stack says
        // nothing about WebGPU.
        const needsGpu =
            spec.map != null ||
            spec.plot != null ||
            (Array.isArray(spec.compute) && spec.compute.length > 0);
        if (needsGpu) {
            const support = await detectWebGpuSupport();
            if (!support.supported) {
                const message =
                    support.reason ??
                    'Autark nodes need WebGPU, which this browser does not provide.';
                return { written, gpuBlocked: message, refusal: { message, told: 'gpu' } };
            }
        }
        gpuBlocked = null;
        // A document that draws loads the grammar, whose arrangeViews gives
        // each view its pane, as every host of the grammar arranges a
        // document's views: by its `layout`, stacked without one. A layout
        // the grammar cannot arrange is refused in its words.
        const grammarModule = spec.map != null || spec.plot != null ? await import('@urban-toolkit/autk-grammar') : null;
        let arrangement: ViewArrangement | null = null;
        if (grammarModule) {
            try {
                arrangement = grammarModule.arrangeViews(spec);
            } catch (err) {
                return { written, gpuBlocked, refusal: { message: describeError(err), told: 'toast' } };
            }
        }
        return { written, gpuBlocked, spec, grammarModule, arrangement };
    } catch (error) {
        return { written, gpuBlocked, failed: { error } };
    }
}

export type AutkBehaviorOptions = {
    /**
     * Whether a failed run marks the node errored, as an Autark node's does, so
     * the nodes it feeds say so. A Map Editor node draws its input through this
     * map: a map that cannot draw says so in its body, and the node's run
     * stands as it ran.
     */
    marksNodeErrored?: boolean;
    /**
     * Whether each run is listed among the node's runs in the provenance drawer, as every node
     * lists its own (#860). The Map Editor node's map draws under that node's
     * id, and a draw of it is not a run of that node, as a chart's redraw for a
     * recolored scenario box is not (useVega's `recordsProvenance`).
     */
    recordsProvenance?: boolean;
    /**
     * Whether a draw keeps the view of the maps the last draw made. Only the
     * first draw frames the layers and turns them by the document's camera
     * (`frameMaps`); each later one puts back the camera the person zoomed
     * and panned to (`keepMapViews`), unless the map's camera in the document
     * changed, which frames and turns it again. A map a Map Editor node feeds
     * always does, so an edit, and the Commit after it, leave the map where
     * it was.
     */
    keepsView?: boolean;
    /**
     * Told once a run, with what the selection tags on the node that keep what
     * they hold read it by, and the report of the selection the node shows
     * (*told*): as it draws, those whose map tiles it put back, with the
     * report it told of them, before that report is read; as it ends, when it
     * failed before it drew, those that hold map tiles, which the next draw
     * puts back, with the last report when the maps drawn before it stay; none
     * for a run that has nothing to draw. Null from a run asked for while a
     * drawing is under way: that of its own document tells. Null too from a
     * map drawn as its dataflow opens (`Drawing.opensWith`), whose tags stay as
     * they are. A redraw for a Map Editor node's edit tells nothing, and
     * neither does a drawing another replaced.
     */
    onTagsKept?: (kept: readonly TagRead[] | null, told?: unknown) => void;
    /**
     * The saved dataflow whose canvas the node is on, which keeps what a run
     * of it loads and computes as the node's last result (autkHandOn
     * `handOnOutput`), or, on a watched canvas, is only told which step made
     * it: none on a canvas never saved.
     */
    dataflowId?: string | null;
    /**
     * Whether the tab only watches that dataflow (`surelyWatches`): rows a map
     * makes again go on with no request (`RanStep`).
     */
    watched?: boolean;
    /**
     * Whether the server is told which document a node that only loads data
     * loads (autkLayerMaterialize `LoadTold`), as a page whose runs are its own
     * does: a watcher's, and a hosted guest's on one of Curio's dataflows.
     */
    namesItsLoad?: boolean;
};

export const useAutkGrammarBehavior = (
    data: NodeBehaviorData,
    nodeState: UseNodeStateReturn,
    {
        marksNodeErrored = true, recordsProvenance = true, keepsView = false, onTagsKept, dataflowId, watched = false,
        namesItsLoad = false,
    }: AutkBehaviorOptions = {},
): NodeBehaviorResult => {
    const toasts = useToastContext();
    const wrapperRef = useRef<HTMLDivElement>(null);
    // Set when the browser cannot run Autark at all (#201). Renders an
    // in-node explanation instead of the map container, so the node says why
    // it is empty rather than looking like it simply produced nothing.
    const [gpuBlocked, setGpuBlocked] = useState<string | null>(null);
    // The fallback panel's "Check again" is re-probing (#272).
    const [gpuChecking, setGpuChecking] = useState(false);
    // The last spec handed to applyGrammar, so "Check again" can re-run it the
    // moment WebGPU answers instead of asking the user to press play again.
    const lastSpecRef = useRef<string | null>(null);
    // What kind of step this spec is, so the body can say so. A data-only or
    // compute-only node has no map/plot to draw, and used to render a blank
    // box under a green "Done" chip - indistinguishable from a node that
    // never ran or silently failed (#282). Seeded from the authored spec so the
    // pre-run body already says what running it will do; updated on every run.
    const [specKind, setSpecKind] = useState<AutkSpecKind>(() =>
        classifyAutkSpecString((data as any).code || data.defaultCode),
    );

    // Grammar instance and last-run spec, kept in refs so effects can access
    // them without causing re-renders.
    const grammarRef = useRef<any>(null);
    const specRef    = useRef<any>(null);
    // The panes of the views of the document the grammar ran, as its
    // arrangeViews places them, which give each view the key the grammar
    // knows it by (autkViews `mapKey`, `plotKey`).
    const panesRef   = useRef<ViewPanes | null>(null);
    // The rows of panes the last run arranged its views in: a notebook cell
    // gives each row a map's height (utils/notebookLayout).
    const [viewRows, setViewRows] = useState(1);
    // Unsubscribe functions returned by grammar.interactions.on(); cleared and
    // re-populated on every applyGrammar call and on unmount.
    const interactionOffRef = useRef<Array<() => void>>([]);
    // The select each view of the last draw sent, by the key it is sent
    // under (utils/autkSelects): `autk_selection` for a node of one view, one
    // per view for a node of several, as a Vega-Lite chart keeps one per
    // param. Kept until the node is drawn again, which empties those that
    // held a selection.
    const heldSelectsRef = useRef<Map<string, AutkSelect>>(new Map());
    // What the linked views had sent the node when a person last picked tiles
    // on each of its maps, by the key of the map's select: all of it is older
    // than that pick (`lightTiles`).
    const receivedAtPickRef = useRef(new Map<string, ReadonlySet<Received>>());
    const receivedNow = (): readonly Received[] => {
        const told = (dataRef.current as any).interactions;
        return Array.isArray(told) ? told : NONE_RECEIVED;
    };
    // What the linked views told the node: the newest, and what a Map Editor
    // node's own pick leaves lit beside it (`exceptOn`, providers/flow/
    // interactionRoutes `receivedByMap`), but none that a person's own pick in
    // the node's views had taken the place of (*takenRef*, what the node held
    // by then).
    const takenRef = useRef<readonly Received[]>(NONE_RECEIVED);
    const heard = () => {
        const all = receivedNow();
        const taken = new Set(takenRef.current.map(({ details }) => details));
        return {
            newest: all.filter(({ exceptOn }) => exceptOn === undefined),
            before: all.filter(({ exceptOn, details }) => exceptOn !== undefined && !taken.has(details)),
        };
    };
    // The empty selects a draw tells of the picks it lost, while it puts the
    // agents' selections back: the flow reads the last report of a moment, so
    // each of those holds them too.
    const lostSelectsRef = useRef<Array<[string, AutkSelect]>>([]);
    // The report the node told last, and who hears what its tags keep.
    const toldRef = useRef<unknown>(undefined);
    const onTagsKeptRef = useRef(onTagsKept);
    onTagsKeptRef.current = onTagsKept;
    // Disposer for the map canvas's window-bound pointer listeners (the
    // press guard), cleared and re-populated on
    // each applyGrammar run with a map, and on unmount.
    const pickFixCleanupRef = useRef<(() => void) | null>(null);
    // Destroys the last run's maps and lets its grammar go, which stops its
    // plots following their elements (adapters/node/autkMapDrawing): when the
    // next run removes their canvas, and when the node leaves the page. Its
    // database ended as the run did (autkDbClose).
    const destroyMapsRef = useRef<(() => void) | null>(null);
    const destroyLastMaps = () => {
        destroyMapsRef.current?.();
        destroyMapsRef.current = null;
    };
    // With keepsView: the view of the maps the last draw made, taken before
    // they are destroyed, which the next draw puts back.
    const keptViewsRef = useRef<Array<MapView | null> | null>(null);
    // Where a person left each map's lens, taken before the maps are
    // destroyed, which every draw puts back (autkMapLens).
    const lensesLeftRef = useRef<LensesLeft>(new Map());
    // The drawing a redraw for a Map Editor node's edit is to replace, which
    // stays on the page, alive and out of reach, until the redraw has drawn
    // its own in its place (`holdLastDrawing`, `showRedrawn`). While the
    // node's refs still hold its grammar, that grammar draws what the node no
    // longer holds, so nothing lights on it (`grammarDrawn`), and until the
    // redraw shows, nothing reads the node's maps (`grammarShown`).
    const heldDrawingRef = useRef<{
        grammar: any; spec: any; panes: ViewPanes | null; elements: HTMLElement[]; destroy: () => void;
    } | null>(null);
    const grammarDrawn = () => (heldDrawingRef.current?.grammar === grammarRef.current ? null : grammarRef.current);
    const grammarShown = () => (heldDrawingRef.current ? null : grammarRef.current);
    const letHeldDrawingGo = () => {
        const held = heldDrawingRef.current;
        heldDrawingRef.current = null;
        held?.destroy();
        held?.elements.forEach((element) => element.remove());
    };
    // The node hears no more of its last drawing: not its interactions, nor
    // the pointer listeners of its canvases, which live on window, so they
    // would leak and fire for a canvas no longer shown otherwise.
    const stopHearingDrawing = () => {
        interactionOffRef.current.forEach((off) => off());
        interactionOffRef.current = [];
        pickFixCleanupRef.current?.();
        pickFixCleanupRef.current = null;
    };
    // What a run lets go of its node's last drawing as it starts (runGrammar),
    // and what a drawing no longer wanted lets go of its own as it ends
    // (drawGrammar): the interactions its grammar sends and the window's
    // pointer listeners of its canvases, its maps, their view taken first
    // where the next draw keeps it (*keepView*), each by its map's key in the
    // document it was drawn from, with where a person left its lens, and its
    // grammar, so its plots stop following their elements; then what the
    // node's body shows, its canvases and any notice. The drawing a redraw
    // held goes the same way. Maps already let go have no view to take: the
    // views taken as they went are the ones kept.
    const letLastDrawingGo = (keepView: boolean) => {
        stopHearingDrawing();
        const last = heldDrawingRef.current
            ?? (grammarRef.current && destroyMapsRef.current ? { grammar: grammarRef.current, panes: panesRef.current } : null);
        if (last) {
            if (keepView) keptViewsRef.current = mapViews(last.grammar, last.panes);
            lensesLeftRef.current = lensesLeft(last.grammar, lensesLeftRef.current);
        }
        destroyLastMaps();
        letHeldDrawingGo();
        const wrapper = wrapperRef.current;
        if (!wrapper) return;
        while (wrapper.firstChild) wrapper.removeChild(wrapper.firstChild);
        clearEmptyState(wrapper);
    };
    // As a redraw starts: the node's last drawing stays on the page, held, and
    // the redraw gets a sheet over it to draw in unseen. A redraw that
    // follows one no longer wanted finds the drawing held already. Null when
    // the node shows no drawing to hold.
    const holdLastDrawing = (): HTMLElement | null => {
        const wrapper = wrapperRef.current;
        const destroy = destroyMapsRef.current;
        if (!wrapper) return null;
        if (!heldDrawingRef.current) {
            if (!destroy || !grammarRef.current) return null;
            stopHearingDrawing();
            destroyMapsRef.current = null;
            // A redraw can end with nothing drawn: the draw after it keeps this view.
            keptViewsRef.current = mapViews(grammarRef.current, panesRef.current);
            lensesLeftRef.current = lensesLeft(grammarRef.current, lensesLeftRef.current);
            grammarMaps(grammarRef.current).forEach(leaveEditMap);
            heldDrawingRef.current = {
                grammar: grammarRef.current, spec: specRef.current, panes: panesRef.current,
                elements: holdInPlace(wrapper), destroy,
            };
        }
        return unseenSheet(wrapper);
    };
    // What a redraw that nobody will see lets go of as it ends: its own maps
    // and its *sheet*. The drawing it was to replace is the node's again, for
    // the draw that follows.
    const letRedrawGo = (sheet: HTMLElement) => {
        stopHearingDrawing();
        destroyLastMaps();
        sheet.remove();
        const held = heldDrawingRef.current;
        if (!held) return;
        grammarRef.current = held.grammar;
        specRef.current = held.spec;
        panesRef.current = held.panes;
    };
    // A redraw that ends before the page shows it: one no longer wanted
    // (*dropped*) lets go of its own, and the drawing held stays for the draw
    // that follows. One that failed leaves the node as a failed run does, with
    // what it drew, if it drew, and without the drawing it was to replace.
    const endRedraw = (sheet: HTMLElement, dropped: boolean) => {
        if (dropped) {
            letRedrawGo(sheet);
            return;
        }
        if (grammarDrawn()) {
            registerRedrawn();
            showSheet(sheet);
        } else sheet.remove();
        letHeldDrawingGo();
    };
    // Whether the node is on the page. It turns false in the commit that takes
    // the node off the page (the layout effect below), the moment its canvas
    // goes, so a run that goes on in that same moment already reads it.
    //
    // A node that leaves while its run is under way (File > New dataflow, a
    // deleted node) drops the run. The run makes no grammar after that, and
    // nothing it says reaches the page: no toast, no output, no rows handed
    // on. Its database ends at once (`supersede`, below). Curio does not stop
    // autk-grammar's own run; a step under way finishes. Its map then finds
    // no canvas, and that failure is dropped too, or it draws on the canvas
    // that left, and that map is destroyed at once.
    const mountedRef = useRef(true);
    const leftPage = () => !mountedRef.current;
    // What a run tells the person, while its node is on the page and the
    // drawing under way is still wanted (`supersede`, below).
    // A map drawn as its dataflow opens (`opensWith`, below) raises no toast,
    // nor does a step a dashboard's page runs to have a raster made again.
    const showToast: typeof toasts.showToast = (...args) =>
        leftPage() || drawingRef.current?.cancel.signal.aborted || drawingRef.current?.opensWith || askedQuietly(data.nodeId)
            ? () => undefined
            : toasts.showToast(...args);
    // What a run hands to the nodes this one feeds, while it is on the page,
    // and how (`OutputOptions`), when it says.
    const handOn = (...handed: [output: unknown, options?: OutputOptions]) => {
        if (!leftPage()) data.outputCallback?.(data.nodeId, ...handed);
    };
    // The toast is transient and the node UI has no error tab, so a failure
    // also goes to the console, the only durable place tooling (and the e2e
    // browser-log dump) can read it from. A dropped run's is no node error,
    // nor is that of a drawing no longer wanted (`supersede`, below).
    const logFailure = (message: string) => {
        if (leftPage()) console.info('[autk-grammar] dropped the run of a node that left the page:', message);
        else if (drawingRef.current?.cancel.signal.aborted) console.info('[autk-grammar] dropped a run its node ran again:', message);
        else console.error('[autk-grammar] node error:', message);
    };
    // Always-current ref to data so grammar event callbacks never close over a
    // stale data object (grammar subscriptions outlive individual renders).
    const dataRef = useRef(data);
    useEffect(() => { dataRef.current = data; });
    // The input this node last handed on as it came, when its last run only
    // drew its input (runGrammar); null while other rows wait to be drawn.
    const handedInputRef = useRef<unknown>(null);
    // Hands that input on again with the selection that came back on one of
    // several since, so the nodes below show it too. An input that is one
    // table goes on at a run alone, as in a Vega chart (hook/useVega.ts).
    const handOnSelection = () => {
        const { input } = dataRef.current;
        const handed = handedInputRef.current;
        if (handed === null || input === handed || isSelectionEcho(input) || echoedCircles(input, handed).length === 0) return;
        handedInputRef.current = input;
        handOn(input, { ranNothing: true });
    };
    // What the node tells the flow it selects, kept as the last it told.
    const tell = useCallback((report: Record<string, unknown>) => {
        toldRef.current = report;
        const d = dataRef.current;
        d.interactionsCallback?.(report, d.nodeId);
    }, []);
    // The node's own selection, sent as its view's: a pick or a brush of
    // autk-map's or autk-plot's, in the view that made it, or a pick a Map
    // Editor node's tools make on the map it edits. A node of one
    // view sends it under `autk_selection`; a node of several sends every
    // view's select it holds, as a Vega-Lite chart sends its params, each
    // under its view's key, the one made now at priority 1 and the others at
    // 0, oldest first (utils/autkSelects). Each is kept, so a draw that is
    // not an edit's says each selection is gone (below), but the map tiles a
    // tag holds. One a draw puts back (*drawnAgain*) is marked so in that
    // report alone.
    // The sync whose rows light: the last asked, which reads the newest selections.
    const syncTurnRef = useRef(0);
    // What the node last asked a grammar to light on each view, by the view's
    // key (autkViews `lightViews`), for the grammar it asked.
    const litRef = useRef<{ grammar: any; lit: Map<string, string> }>({ grammar: null, lit: new Map() });
    const sendOwnSelection = useCallback((selection: SentSelection, view?: Pick<DrawnView, 'kind' | 'index'>, drawnAgain = false) => {
        // autk-map lights a pick on the map that made it, and the grammar's
        // links carry a pick or a brush on to the views they join: what the
        // views light is no longer what the node last asked, so the next
        // selection it receives lights every view again.
        litRef.current = { grammar: null, lit: new Map() };
        const detail = selection[EDIT_SELECTION];
        const key = selectionKeyOf(panesRef.current, view);
        const held = heldSelectsRef.current;
        held.delete(key);
        if (detail) held.set(key, detail);
        const details = key === AUTK_SELECTION
            ? selection
            : Object.fromEntries([...lostSelectsRef.current, ...held].map(([k, select]) => [k, { ...select, priority: k === key ? 1 : 0 }]));
        tell(drawnAgain ? { ...details, [key]: { ...details[key], [DRAWN_AGAIN]: true } } : details);
    }, [tell]);
    // The document as written, its chips unresolved: what a run's record
    // holds, since the provenance drawer puts a run's code back in the editor.
    // Read as a run starts, so a run queued behind another reads its own.
    const writtenRef = useRef('');
    writtenRef.current = String((isEmptySpecBuffer(nodeState.code) ? data.defaultCode : nodeState.code) ?? '');

    // Memoizes the backend data load (a DuckDB artifact reference) keyed on the
    // authored data sources + upstream identity, so re-running the grammar after
    // an unrelated edit (e.g. tweaking map colors) does not re-load OSM/PBF in
    // the backend. The cached DuckDB artifact stays valid until the data section
    // or the upstream input changes.
    const dataCacheRef = useRef<{ key: string; ref: { path: string; dataType: string }; told: boolean } | null>(null);
    // What a node that draws and also loads or computes kept in the sandbox
    // of what it handed on last: a redraw that hands on the same tables (a
    // color edit) hands that on again, and stores nothing (autkHandOn
    // `handOnOutput`).
    const storedHandOnRef = useRef<StoredHandOn | null>(null);

    // The input, read once per input object and shared by the render path,
    // the compute path and the highlight sync (utils/autkInput).
    const inputReadRef = useRef<{ input: unknown; read: Promise<GrammarInput> } | null>(null);
    const readInput = (input: unknown): Promise<GrammarInput> => {
        if (inputReadRef.current?.input !== input) {
            const read = readAutkCircles(input);
            inputReadRef.current = { input, read };
            // A failed read is not kept: the next run tries again.
            read.catch(() => {
                if (inputReadRef.current?.read === read) inputReadRef.current = null;
            });
        }
        return inputReadRef.current!.read;
    };
    // The inputs of the Map Editor nodes that feed the map, each read once
    // per input object, as the map's own is.
    const fedReadsRef = useRef(new Map<unknown, Promise<GrammarInput>>());
    const readFed = (input: unknown): Promise<GrammarInput> => {
        const reads = fedReadsRef.current;
        if (!reads.has(input)) {
            const read = readAutkInput(input);
            reads.set(input, read);
            read.catch(() => {
                if (reads.get(input) === read) reads.delete(input);
            });
        }
        return reads.get(input)!;
    };
    // How each loaded input table's positions map to the input's rows
    // (loadableSource), by key (tableKeyOf): a pick or a highlight goes
    // through it, so a position always names the row the Data Pool and the
    // other charts mean.
    const loadOrdersRef = useRef<Record<string, LoadOrder>>({});
    // Each input table's features as they came, by key: the rows a pick or a
    // brush reads the key columns of, when its view names them (selectFields).
    const inputFeaturesRef = useRef<Record<string, readonly any[]>>({});
    // What the last draw's maps were handed of each table, as autk-db exported
    // it, which can leave rows out and keep the others in an order of its own
    // (`tables`, by key, kept as the draw ended: its database ends then), and
    // the input row each position of its layer stands for (`drawnRows`): read
    // the first time a pick or a highlight on that layer needs it, by key.
    // `tagged` holds the keys of the tables whose features carry their input
    // row. `marks` holds the layers of marks the maps drew, each with the input
    // row of each of its marks (autkMapState `markLayersOf`).
    const drawnRef = useRef<{
        grammar: unknown;
        tagged: ReadonlySet<string>;
        tables: ReadonlyMap<string, readonly any[]>;
        marks: readonly MarkLayer[];
        rows: Map<string, Promise<number[] | null>>;
    } | null>(null);
    // The layers of marks that map *index* of *grammar* drew of the table of *key*.
    const marksDrawnOf = (grammar: unknown, index: number | undefined, key: string): MarkLayer[] =>
        (drawnRef.current?.grammar === grammar ? drawnRef.current!.marks : []).filter((layer) => layer.index === index && layer.key === key);
    // A table a map of the last draw drew, as it was handed its features, or
    // null for one no map drew.
    const drawnFeaturesOf = (grammar: any, workspace: string | undefined, table: string): Promise<any[] | null> | null => {
        const drawn = drawnRef.current;
        const kept = drawn && drawn.grammar === grammar ? drawn.tables.get(autkTableKey(workspace, table)) : undefined;
        return kept ? Promise.resolve(kept as any[]) : null;
    };
    // Null for a table whose order is known without it: one a document loads
    // itself, or none of this draw's maps drew.
    // Each table a pass of the last draw wrote from the input's, by key
    // (tableKeyOf): the input table whose rows it holds (writtenTables), by
    // name, followed through passes that write from one another, in the
    // pass's workspace. A pick on it names that table's rows, and a selection
    // of them lights it.
    const writtenFromRef = useRef<Record<string, string>>({});
    // The input table whose rows *table*, a table of *workspace*, holds, by
    // name: a pass's root is a table of the pass's own workspace.
    const rowsTableOf = (table: string | undefined, workspace?: string): string | undefined => {
        const root = table === undefined ? undefined : writtenFromRef.current[autkTableKey(workspace, table)];
        if (!root) return table;
        return workspace !== undefined && root.startsWith(`${workspace}/`) ? root.slice(workspace.length + 1) : root;
    };
    // The positions are those the layer of *table* drew on the map of index
    // *mapIndex* (autkViews), else on the last map that draws it: those of the
    // marks of the layer *layerId*, when it is one of marks.
    const drawnRowsOf = (
        grammar: any, workspace: string | undefined, table: string, mapIndex?: number, layerId?: string,
    ): Promise<number[] | null> | null => {
        const drawn = drawnRef.current;
        const key = autkTableKey(workspace, table);
        const marks = marksDrawnOf(grammar, mapIndex, key).find(({ id }) => id === layerId);
        if (marks) return Promise.resolve(marks.rows);
        const features = drawn?.tagged.has(key) ? drawnFeaturesOf(grammar, workspace, table) : null;
        if (!drawn || !features) return null;
        const rowsKey = mapIndex === undefined ? key : JSON.stringify([mapIndex, key]);
        if (!drawn.rows.has(rowsKey)) {
            drawn.rows.set(rowsKey, features.then((list) => drawnRows(list, mapLayerOf(grammar, table, mapIndex)?.components)));
        }
        return drawn.rows.get(rowsKey)!;
    };
    // The input row each row of a table a pass of this draw wrote stands for,
    // as a plot of it holds them: every feature the pass kept, in the order
    // autk-db stores them, read back from what it exported. Null for any
    // other table, whose rows a plot holds as Curio loads them.
    const writtenRowsOf = (grammar: any, table: string, workspace?: string): Promise<number[] | null> | null => {
        const drawn = drawnRef.current;
        const exports = grammar?.data;
        // autk-grammar's `data` lists a table a pass computed under its key.
        const key = autkTableKey(workspace, table);
        if (!drawn || drawn.grammar !== grammar || !writtenFromRef.current[key] || !drawn.tagged.has(key)
            || !exports || typeof exports !== 'object' || !(key in exports)) return null;
        const rowsKey = `written:${key}`;
        if (!drawn.rows.has(rowsKey)) {
            drawn.rows.set(rowsKey, Promise.resolve(exports[key]).then((fc: any) => drawnRows(fc?.features), () => null));
        }
        return drawn.rows.get(rowsKey)!;
    };

    // What the node knows about its input edge, asked the way the Vega-Lite
    // node asks (hook/useGrammarInputState).
    const { connected, upstreamErrored, upstreamRunning, upstreamStopped, upstreamDownloads } =
        useGrammarInputState(data.nodeId);
    // A fresh list each render: the notice changes with what it says.
    const downloadsSaid = upstreamDownloads.join('\n');
    // A failed node says so to the nodes it feeds, as a failed code node does.
    const { markNodeErrored, workflowNameRef, nodes: flowNodes, edges: flowEdges, dashboardOn } = useFlowContext() as {
        markNodeErrored?: (nodeId: string) => void;
        workflowNameRef?: React.MutableRefObject<string>;
        nodes?: any[];
        edges?: any[];
        dashboardOn?: boolean;
    };
    // One line per table/layer the last successful run produced. Null while
    // running and after an error, so a stale summary never outlives its data.
    // A step that draws nothing opens on a canvas with what the load says of
    // the result it restored, as a code node does.
    const [runSummary, setRunSummary] = useState<string | null>(
        !dashboardOn && (specKind === 'data' || specKind === 'compute') && nodeState.output?.code === 'success'
            ? String(nodeState.output.content)
            : null,
    );
    // The canvas's nodes as they are now, whose tags on this node a draw reads.
    const flowNodesRef = useRef(flowNodes);
    flowNodesRef.current = flowNodes;
    // Without WebGPU a dashboard raises no toast: a pinned map's tile says so
    // in its panel, and the tiles below a step the visitor cannot see name
    // that step (useDashboardRun). The canvas toasts, as the node is there.
    const showGpuToast = (message: string) => {
        if (!dashboardOn) showToast(message, 'error');
    };
    // What fails on a drawn map, where no run fails with it: its R key, a
    // hidden map framed once it is shown, its camera tour, a raster's edges.
    // The map stays as it is, so it is a warning, on the console and, but on
    // a dashboard, in a toast, never a node error.
    const reportMapProblem = (message: string) => {
        console.warn('[autk-map]', message);
        if (!dashboardOn) showToast(message, 'warning');
    };
    // The Map Editor nodes that feed this map on data edges (#662), each with
    // the edits its code holds: the map draws each one's input with its edits,
    // before Commit edits as after (utils/editFeatures/mapEditsPreview), and
    // keeps its view when it draws again. Only a map one feeds listens for
    // code edits, which a code put back or typed makes with no change of the
    // flow's state; every other map is as it was.
    const editFed = fedByInteraction(data.nodeId, flowNodes ?? [], flowEdges ?? []);
    useSyncExternalStore(editFed ? subscribeToCodeEdits : NO_CODE_EDITS, editFed ? codeEditRevision : NO_REVISION);
    const feeds = editFed ? editFeedsOf(data.nodeId, flowNodes ?? [], flowEdges ?? []) : [];
    const feedsRef = useRef<EditFeed[]>(feeds);
    feedsRef.current = feeds;
    const editFedRef = useRef(editFed);
    editFedRef.current = editFed;
    // The view a Map Editor node feeding the map edits: the one its interaction
    // edge names at this node's end (`in/out@<id>`); none, the node's first map.
    const editView = editFed ? editedMapView(data.nodeId, flowNodes ?? [], flowEdges ?? []) : null;
    const editViewRef = useRef(editView);
    editViewRef.current = editView;
    /** The index of the map the Map Editor node edits among *panes*: the map its edge names, else the first. */
    const editIndexOf = (panes: ViewPanes | null): number => Math.max(mapIndexOf(panes, editViewRef.current), 0);
    // A pick a Map Editor node's tools make on the map the node edits, whose
    // select it is. autk-map hears none of it: a click on nothing that clears
    // a pick lights the views again, by what they receive.
    const sendEditSelection = useCallback((selection: SentSelection) => {
        const view = { kind: 'map' as const, index: editIndexOf(panesRef.current) };
        const before = heldSelectsRef.current.get(selectionKeyOf(panesRef.current, view));
        personPicked(view);
        sendOwnSelection(selection, view);
        if (holdsSelection(before) && !holdsSelection(selection[EDIT_SELECTION])) syncHighlightsNow();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [sendOwnSelection]);

    // An agent's selection in this node's views (an agent's `view.select`):
    // the entries the dataflow holds by view, `*` for a node of one view,
    // else the view's `id`. Each goes into its view over the rows this tab's
    // input holds, on the layer whose key columns (`selectFields`) name the
    // entry's field: lit as a pick on those rows lights (`syncHighlights`),
    // and sent as the view's own selection, as the pick would send it, marked
    // as the agent's (utils/references/agentSelections). One on `tile_id`, on
    // a map whose tiles people select, stands for tiles of that map, which no
    // row holds (autkTileSelection `agentTilesOn`). A person's pick in
    // the view takes its place in this tab alone, until Show, and so do the
    // tiles its tags hold instead (`letTaggedTilesStay`); taken off, the
    // view goes back to what its select held before. None on the dashboard.
    const agentEntriesRef = useRef<Record<string, AgentSelectionEntry>>({});
    agentEntriesRef.current = dashboardOn ? {} : agentSelectionEntries((data as any).sharedSelections);
    // By entry key: the change whose selection the view shows, the change a
    // person's pick took the place of in this tab, what the view's select
    // held before it showed an agent's, and the select it went back to, which
    // its rows light until a person picks or the node draws again.
    const agentShownRef = useRef(new Map<string, string>());
    const agentDismissedRef = useRef(new Map<string, string>());
    const agentBeforeRef = useRef(new Map<string, AutkSelect | undefined>());
    const agentRestoredRef = useRef(new Map<string, AutkSelect>());
    // The entry keys this node told a status of.
    const agentToldRef = useRef(new Set<string>());
    const tellAgentStatus = (key: string, status: Parameters<typeof setAgentSelectionStatus>[2]) => {
        if (status) agentToldRef.current.add(key);
        else agentToldRef.current.delete(key);
        setAgentSelectionStatus(data.nodeId, key, status);
    };
    const agentMark = (change: string | null) => ({ [AGENT_CHANGE]: change }) as Record<string, string | null>;

    /** The entry key of *view*, among *panes*: `*` for a node of one view, else the view's `id`; null for a view without one. */
    const agentKeyOfView = (view: Pick<DrawnView, 'kind' | 'index'>, panes: ViewPanes = panesRef.current ?? []): string | null => {
        if (panes.length <= 1) return NODE_VIEW;
        const pane = panes.find((p) => p.kind === view.kind && p.index === view.index);
        return typeof pane?.id === 'string' && pane.id !== '' ? pane.id : null;
    };
    /** The view of the last draw the entry key *key* names, its document entry and its workspace. */
    const agentViewOf = (key: string): (DrawnView & { workspace: string | undefined }) | null => {
        const spec = specRef.current;
        if (!spec) return null;
        const panes = panesRef.current ?? [];
        let where: Pick<DrawnView, 'kind' | 'index'> | null = null;
        if (key === NODE_VIEW) {
            if (panes.length > 1) return null;
            if (panes.length === 1) where = { kind: panes[0].kind, index: panes[0].index };
            else if (mapEntries(spec).length > 0) where = { kind: 'map', index: 0 };
            else if (plotEntries(spec).length > 0) where = { kind: 'plot', index: 0 };
        } else {
            const pane = panes.find((p) => p.id === key);
            if (pane) where = { kind: pane.kind, index: pane.index };
        }
        if (!where) return null;
        const entry = where.kind === 'map' ? mapEntries(spec)[where.index] : plotEntries(spec)[where.index];
        return entry ? { ...where, entry, workspace: autkWorkspaceOf(entry) } : null;
    };
    /** The table *entry* is on in *view* (its layer, else the map's picking layer, or the plot's), and that table's key columns when they name the entry's field. */
    const agentLayerOf = (view: DrawnView, entry: AgentSelectionEntry): { layer: string; fields: string[] } | null => {
        const layer = view.kind === 'plot' ? view.entry?.dataRef : (entry.layer ?? pickLayerOf(view.entry));
        if (typeof layer !== 'string' || (view.kind === 'plot' && entry.layer !== undefined && entry.layer !== layer)) return null;
        // A map can draw several layers of one table, of which one names its rows.
        const keyed: any[] = view.kind === 'plot'
            ? [view.entry]
            : (Array.isArray(view.entry?.layerRefs) ? view.entry.layerRefs : []).filter((l: any) => l?.dataRef === layer);
        const fields = keyed.map(selectFieldsOf).find((named) => named?.includes(entry.field));
        return fields ? { layer, fields } : null;
    };
    /** The rows of the input table *layer* of *workspace* holding *entry*'s values, as a pick reads them, and how many values they hold. */
    const agentRowsOf = (entry: AgentSelectionEntry, layer: string, workspace: string | undefined) => {
        const features = inputFeaturesRef.current[autkTableKey(workspace, layer)] ?? [];
        const rows = featureRows({ features: features as any[] });
        const picked = rowsOfAgentSelection(entry, rows);
        return { features, picked, here: valuesHere(entry, rows, picked) };
    };
    /** The map tiles *entry* stands for on *view*, and their zoom: null for a view that is no map whose tiles people select, and for an entry on a layer's rows. */
    const agentTilesIn = (view: Pick<DrawnView, 'kind' | 'index'>, entry: AgentSelectionEntry): (AgentTiles & { zoom: number }) | null => {
        const map = view.kind === 'map'
            ? tileMapsOf(grammarRef.current, specRef.current, panesRef.current).find(({ index }) => index === view.index)
            : undefined;
        const tiles = agentTilesOn(map, entry);
        return map && tiles ? { ...tiles, zoom: map.zoom } : null;
    };
    /**
     * What *entry* selects in *view*: the select a pick of it sends, on the
     * map's tiles or on the rows of the layer `agentLayerOf` finds, and how
     * many of its values are there; for tiles, how many the map selects of
     * those it stands for (*count*). Null when the view holds neither.
     */
    const agentSelectIn = (view: DrawnView & { workspace: string | undefined }, entry: AgentSelectionEntry): { select: AutkSelect; here: number; count?: number } | null => {
        const tiles = agentTilesIn(view, entry);
        if (tiles) return { select: tilesTold(tiles.numbers, tiles.zoom), here: tiles.numbers.length, count: tiles.count };
        const layer = agentLayerOf(view, entry);
        if (!layer) return null;
        const { features, picked, here } = agentRowsOf(entry, layer.layer, view.workspace);
        const values = keyValues(picked, features, layer.fields);
        return {
            select: {
                type: values.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
                data: values,
                priority: 1,
                source: NodeType.AUTK_GRAMMAR,
                layerRef: rowsTableOf(layer.layer, view.workspace),
            },
            here,
        };
    };
    /** A person's own pick or brush in *view*: it takes the agent's place there, in this tab alone. */
    const personPicked = (view: Pick<DrawnView, 'kind' | 'index'>) => {
        const key = agentKeyOfView(view);
        if (key === null) return;
        agentRestoredRef.current.delete(key);
        const changeId = agentShownRef.current.get(key);
        if (changeId === undefined) return;
        agentShownRef.current.delete(key);
        agentBeforeRef.current.delete(key);
        agentDismissedRef.current.set(key, changeId);
        const status = agentSelectionStatus(data.nodeId, key);
        if (status) tellAgentStatus(key, { ...status, state: 'dismissed' });
    };
    /** Takes the agent's selection out of *view*: its select goes back to what it held before, told marked. */
    const takeAgentOff = (key: string, view: DrawnView) => {
        const before = agentBeforeRef.current.get(key);
        const held = heldSelectsRef.current.get(selectionKeyOf(panesRef.current, view));
        agentShownRef.current.delete(key);
        agentBeforeRef.current.delete(key);
        if (before && holdsSelection(before)) agentRestoredRef.current.set(key, before);
        const select: AutkSelect = before && holdsSelection(before) ? { ...before, priority: 1 } : emptiedSelect(held);
        sendOwnSelection({ [EDIT_SELECTION]: { ...select, ...agentMark(null) } }, view);
    };
    /**
     * Puts *entry*'s selection into *view*, sent as *select*, as a pick of it
     * sends it (`agentSelectIn`), marked, and as a draw's too when one puts it
     * back (*drawnAgain*).
     */
    const putAgentIn = (key: string, view: DrawnView, entry: AgentSelectionEntry, select: AutkSelect, drawnAgain: boolean) => {
        if (!agentShownRef.current.has(key)) {
            agentBeforeRef.current.set(key, heldSelectsRef.current.get(selectionKeyOf(panesRef.current, view)));
        }
        agentShownRef.current.set(key, entry.changeId);
        agentDismissedRef.current.delete(key);
        agentRestoredRef.current.delete(key);
        sendOwnSelection({ [EDIT_SELECTION]: { ...select, ...agentMark(entry.changeId) } }, view, drawnAgain);
    };
    /**
     * Brings each view of the last draw to the entries the dataflow holds now:
     * an entry's selection put in, replaced or taken off, a view whose layer
     * no longer names the entry's field said to have lost it; then the views
     * light again. *drawn*: the draw itself asks, which puts back what the
     * views it replaced had shown.
     */
    const settleAgentSelections = (drawn = false) => {
        if (!grammarRef.current || !specRef.current) return;
        const entries = agentEntriesRef.current;
        let relight = false;
        const keys = new Set([...Object.keys(entries), ...agentShownRef.current.keys(), ...agentToldRef.current]);
        for (const key of keys) {
            const entry = entries[key];
            const view = agentViewOf(key);
            const kind = view?.kind === 'plot' ? 'chart' as const : 'map' as const;
            if (!entry) {
                agentDismissedRef.current.delete(key);
                if (agentShownRef.current.has(key) && view) {
                    takeAgentOff(key, view);
                    relight = true;
                }
                agentShownRef.current.delete(key);
                tellAgentStatus(key, null);
                continue;
            }
            const selected = view ? agentSelectIn(view, entry) : null;
            if (!view || !selected) {
                if (agentShownRef.current.has(key) && view) takeAgentOff(key, view);
                agentShownRef.current.delete(key);
                relight = true;
                tellAgentStatus(key, { changeId: entry.changeId, state: 'gone', here: null, kind });
                continue;
            }
            const { select, ...held } = selected;
            if (agentDismissedRef.current.get(key) === entry.changeId) {
                tellAgentStatus(key, { changeId: entry.changeId, state: 'dismissed', ...held, kind });
                continue;
            }
            if (agentShownRef.current.get(key) !== entry.changeId) {
                putAgentIn(key, view, entry, select, drawn && agentChangeWasShown(data.nodeId, key, entry.changeId));
                relight = true;
            }
            tellAgentStatus(key, { changeId: entry.changeId, state: 'shown', ...held, kind });
        }
        if (relight) syncHighlightsNow();
    };
    const settleAgentRef = useRef(settleAgentSelections);
    settleAgentRef.current = settleAgentSelections;
    /**
     * The rows each view lights of an agent's selection it shows, or of the
     * select it went back to when one was taken off, by the view
     * (`map:<index>`, `plot:<index>`) and the key of the table they land on:
     * rows of the input table *layers* holds for it. One on map tiles has none
     * (`lightTiles`).
     */
    const agentLitRows = (layers: readonly any[]): Map<string, Map<string, number[]>> => {
        const lit = new Map<string, Map<string, number[]>>();
        const add = (view: DrawnView & { workspace: string | undefined }, table: string, rows: (fc: any) => number[]) => {
            const key = autkTableKey(view.workspace, table);
            const fc = layers.find((l) => tableKeyOf(l) === (writtenFromRef.current[key] ?? key))?.geojsonObject;
            if (!fc) return;
            const pane = `${view.kind}:${view.index}`;
            const byTable = lit.get(pane) ?? new Map<string, number[]>();
            byTable.set(key, [...new Set([...(byTable.get(key) ?? []), ...rows(fc)])]);
            lit.set(pane, byTable);
        };
        for (const [key, changeId] of agentShownRef.current) {
            const entry = agentEntriesRef.current[key];
            const view = agentViewOf(key);
            const layer = view && entry?.changeId === changeId && !agentTilesIn(view, entry) ? agentLayerOf(view, entry) : null;
            if (view && entry && layer) add(view, layer.layer, (fc) => rowsOfAgentSelection(entry, featureRows(fc)));
        }
        for (const [key, select] of agentRestoredRef.current) {
            const view = agentViewOf(key);
            if (!view) continue;
            const tables: string[] = view.kind === 'plot'
                ? [view.entry?.dataRef]
                : (Array.isArray(view.entry?.layerRefs) ? view.entry.layerRefs : []).map((l: any) => l?.dataRef);
            const table = tables.find((t) => typeof t === 'string' && rowsTableOf(t, view.workspace) === select.layerRef);
            if (table) add(view, table, (fc) => matchSelections([{ details: { [EDIT_SELECTION]: select }, priority: 1 }], featureRows(fc)));
        }
        return lit;
    };

    // The map tiles people select on this node's maps, by their basemaps
    // (autkTileSelection): what a draw puts back, and what each map lights.
    /**
     * The tiles of *map*, among the views of *panes*, that the agent's
     * selection the dataflow holds for it stands for: null once a person's own
     * took its place in this tab.
     */
    const agentTilesFor = (map: TileMap, panes: ViewPanes | null): AgentTiles | null => {
        const key = agentKeyOfView({ kind: 'map', index: map.index }, panes ?? []);
        const entry = key === null ? undefined : agentEntriesRef.current[key];
        if (key === null || !entry || agentDismissedRef.current.get(key) === entry.changeId) return null;
        return agentTilesOn(map, entry);
    };
    /**
     * On each map *grammar* drew of *spec* in *panes*, a person's tiles that
     * the tags on the node put back (`tilesPutBack`) take the place of an
     * agent's selection that this tab has yet to show there, as a person's
     * pick in this tab would: a page opened again shows what the next run
     * reads. Not while this tab waits to write that selection into the tags
     * (`awaitAgentSelection`), which hold an older one until then.
     */
    const letTaggedTilesStay = (grammar: unknown, spec: any, panes: ViewPanes) => {
        for (const { map, change } of tilesBackOn(grammar, spec, panes).putBack.back) {
            const key = agentKeyOfView({ kind: 'map', index: map.index }, panes);
            const agents = agentTilesFor(map, panes);
            if (change !== null || key === null || !agents || agentShownRef.current.get(key) === agents.change) continue;
            if (!agentSelectionAwaited(data.nodeId, key, agents.change)) agentDismissedRef.current.set(key, agents.change);
        }
    };
    /**
     * What a draw does of the tags on the node, given the maps *grammar* drew
     * of *spec* in *panes*: the tags, the tiles they put back (`tilesPutBack`),
     * and the tiles each map shows then, an agent's in place of a person's.
     */
    const tilesBackOn = (grammar: unknown, spec: any, panes: ViewPanes) => {
        const tags = tagsOnView(flowNodesRef.current ?? [], data.nodeId);
        const maps = tileMapsOf(grammar, spec, panes);
        const before = new Map([...heldSelectsRef.current].flatMap(([key, select]) => {
            const map = maps.find(({ index }) => selectionKeyOf(panes, { kind: 'map', index }) === key);
            return map ? [[map.index, select] as const] : [];
        }));
        const agentTiles = (map: TileMap) => agentTilesFor(map, panes);
        const putBack = tilesPutBack(tags, maps, { ofOneView: panes.length <= 1, agentTiles, before });
        const shown = maps.flatMap((map) => {
            const numbers = agentTiles(map)?.numbers ?? putBack.back.find((back) => back.map === map)?.numbers ?? [];
            return numbers.length > 0 ? [{ map, numbers }] : [];
        });
        return { tags, putBack, shown };
    };
    /**
     * Light the tiles each map of the last draw shows selected (`tilesLit`):
     * they are rows of no table, so they need no input. What a map receives
     * counts only while it is newer than the map's own selection: not when no
     * linked view sent anything since a person picked tiles there, nor when the
     * map holds tiles and every linked view told its selection by itself. While
     * a Map Editor node's action has the click of the map it works on, the
     * tiles light as before it, and what the action picks on a layer takes
     * their place only when it names tiles.
     */
    const lightTiles = () => {
        const grammar = grammarDrawn();
        const panes = panesRef.current;
        const hadClick = soloRef.current?.before;
        const maps = tileMapsOf(grammar, specRef.current, panes).map((map) =>
            (map.index === editIndexOf(panes) && hadClick?.[map.title]?.isClick === true ? { ...map, hasClick: true } : map));
        if (maps.length === 0) return;
        const { newest, before } = heard();
        const [now, then] = [receivedByView(newest, panes), receivedByView(before, panes)];
        if (litRef.current.grammar !== grammar) litRef.current = { grammar, lit: new Map() };
        const { lit } = litRef.current;
        lightViews(grammar, maps.flatMap((map): LitView[] => {
            const view = { kind: 'map' as const, index: map.index };
            const key = selectionKeyOf(panes, view);
            const own = heldSelectsRef.current.get(key);
            const [received, earlier] = [now, then].map(({ whole, byView }) => [...whole, ...(byView.get(`map:${map.index}`) ?? [])]);
            const atPick = receivedAtPickRef.current.get(key);
            const holdsTiles = isTileSelect(own) && holdsSelection(own);
            const givesWay = (told: Received) => holdsTiles && !!told.byItself;
            const agents = agentTilesFor(map, panes);
            const positions = tilesLit(map, {
                agents: agents && agentShownRef.current.get(agentKeyOfView(view) ?? '') === agents.change ? agents : null,
                received: received.every((told) => atPick?.has(told) || givesWay(told)) ? [] : received,
                before: earlier.filter((told) => !givesWay(told)),
                own,
            });
            const tiles: LitView = { kind: 'tiles', index: map.index, title: map.title, positions: positions ?? [] };
            // A selection too large to name stays as it was picked, until another is lit in its place.
            return positions === null && !lit.has(litKey(tiles)) ? [] : [tiles];
        }), lit);
    };

    // The entries put in, replaced or taken off as the dataflow's doc brings
    // them; a node still to be drawn takes them as it draws.
    const agentChanges = Object.entries(agentEntriesRef.current)
        .map(([key, entry]) => `${key}=${entry.changeId}`).sort().join('\n');
    useEffect(() => {
        settleAgentRef.current();
    }, [agentChanges]);
    // The badge's Show: an entry's selection back in this tab's view.
    useEffect(() => {
        const stops = Object.keys(agentEntriesRef.current).map((key) => onShowAgentSelection(data.nodeId, key, () => {
            agentDismissedRef.current.delete(key);
            settleAgentRef.current();
        }));
        return () => stops.forEach((stop) => stop());
    }, [data.nodeId, agentChanges]);
    useEffect(() => () => {
        for (const key of agentToldRef.current) setAgentSelectionStatus(data.nodeId, key, null);
        agentToldRef.current.clear();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [data.nodeId]);

    // The dots of the node's views (contracts/interactionEdges `in/out@<id>`):
    // a node of several views has one per view with an `id`, beside its own,
    // in the order of their panes, read from the document as written, so an
    // edge saved on a view's dot finds it before the node runs. A document
    // that does not read, as while it is typed, keeps the dots it had. A dot
    // an edge still names stays while the edge does, though its view left the
    // document, so the edge shows and can be taken off.
    const documentDotsRef = useRef<{ dots: string[]; ids: string[] }>({ dots: [], ids: [] });
    const writtenDots = viewDotIds(writtenRef.current);
    if (writtenDots !== null) {
        documentDotsRef.current = {
            dots: writtenDots,
            ids: (documentViews(writtenRef.current) ?? []).flatMap((view) => (view.id ? [view.id] : [])),
        };
    }
    const { dots: documentDots, ids: documentIds } = documentDotsRef.current;
    const wiredDots = (flowEdges ?? []).flatMap((edge: any) => {
        if (!isInteractionEdge(edge)) return [];
        const view = edge.source === data.nodeId ? interactionHandleView(edge.sourceHandle)
            : edge.target === data.nodeId ? interactionHandleView(edge.targetHandle) : null;
        return view === null || documentDots.includes(view) ? [] : [view];
    });
    const dotIds = [...documentDots, ...wiredDots.filter((view, at) => wiredDots.indexOf(view) === at)];
    const dotsKey = JSON.stringify([dotIds, documentIds]);
    const dynamicHandles = useMemo<HandleDef[] | undefined>(() => (dotIds.length === 0 ? undefined : viewDots(
        dotIds,
        (view) => (documentIds.includes(view)
            ? `interaction · ${view}`
            : `interaction · ${view} (no view of this node has this id)`),
    )),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [dotsKey]);
    // The document the node draws, when its maps draw an input as map tiles and
    // nothing else of it reads that input (contracts/autkGrammar
    // `autkMapTilesOnly`): a draw never loads it, and it is no table of the
    // run (utils/mapTiledInputs). Null for any other document.
    const tiledDocRef = useRef<any>(null);
    const [readForDraw] = useState(() => readerForDraws(readInput));
    // The input a draw reads: the map's own, with each fed circle drawn from
    // its node's input and edits; read once per input and edits.
    const drawnReadRef = useRef<{ input: unknown; version: string; tiled: unknown; read: Promise<GrammarInput> } | null>(null);
    const readDrawnInput = (input: unknown): Promise<GrammarInput> => {
        const current = feedsRef.current;
        const tiled = tiledDocRef.current;
        if (current.length === 0 && tiled === null) return readInput(input);
        const version = feedsVersion(current);
        const last = drawnReadRef.current;
        if (last === null || last.input !== input || last.version !== version || last.tiled !== tiled) {
            const kept = new Set(current.map((feed) => feed.input));
            for (const fed of [...fedReadsRef.current.keys()]) if (!kept.has(fed)) fedReadsRef.current.delete(fed);
            // A Map Editor's tables come in by the names its run hands them on under, as its output does.
            const read = (tiled === null ? readInput(input) : readForDraw(input, tiled))
                .then((own) => drawnInput(own, current, readFed))
                .then((drawn) => byTheirCircles(drawn, circlesIn(input)));
            drawnReadRef.current = { input, version, tiled, read };
            read.catch(() => {
                if (drawnReadRef.current?.read === read) drawnReadRef.current = null;
            });
        }
        return drawnReadRef.current!.read;
    };
    /** The tables *spec* draws from of *read*, the input as a draw reads it. */
    const drawnSourcesFrom = (read: GrammarInput, spec: any): PreparedAutkInput =>
        autkSourcesFrom(read, spec, { leaveOut: mapTiledFrames(read.frames, tiledDocRef.current), noRows: true });
    // What was set on each layer through the map's menu, kept across that draw too.
    const savedLayersRef = useRef<MapLayerState | null>(null);
    // What the Map Editor node feeding the map asks of it: the table shown
    // alone, and the table an action works on; and each layer's own state
    // before it asked.
    const soloRef = useRef<(EditsView & { before: MapLayerState | null }) | null>(null);
    // Whether the document colors *table* by a value (its layer names getFnv).
    const colorMapped = (table: string): boolean => {
        const maps = specRef.current?.map ? (Array.isArray(specRef.current.map) ? specRef.current.map : [specRef.current.map]) : [];
        return maps.some((m: any) => (m?.layerRefs ?? []).some((lr: any) => lr?.dataRef === table && !!lr?.getFnv));
    };
    // *map*, drawn from *spec*, as that node asks now, after what it asked
    // before (*was*), by tables: by the ids its layers go by (autkMapState
    // showForEdits). True when the layer an action leaves lost what it lit.
    const showAsEditsAsk = (map: any, spec: any, was: EditsView | null, before: MapLayerState | null): boolean => {
        const now = soloRef.current;
        const ids = (view: EditsView): EditsView => ({
            solo: view.solo === null ? null : layerIdFor(spec, view.solo),
            picking: view.picking === null ? null : layerIdFor(spec, view.picking),
        });
        return showForEdits(map, was && ids(was), ids(now ?? { solo: null, picking: null }), before, !!now?.solo && colorMapped(now.solo));
    };
    // Where a Map Editor node feeding the map hears the pointer
    // (`MapEditPointer`): the pane of the map it edits, when the node draws
    // several views; with one, the node's body, which the map fills.
    const [editPane, setEditPane] = useState<HTMLElement | null>(null);
    const bodyRef = useRef<HTMLDivElement>(null);
    /**
     * Hand the Map Editor node feeding the map the map it edits, as *grammar*
     * drew *spec*, its views in *panes*: the map its interaction edge names,
     * else the first. The node's work on that map reads its camera, its layers'
     * ids, and where the draw put a feature's rows, read back from what autk-db
     * exported, which the layer skips while the drawing tools draw the feature
     * reshaped or moved. With the map goes the system the document sets its
     * workspace to, if any, which the map draws in.
     */
    const registerEditedMap = (grammar: any, spec: any, panes: ViewPanes | null) => {
        const index = editIndexOf(panes);
        const entry = mapEntries(spec)[index];
        const workspace = autkWorkspaceOf(entry);
        const inputFeatures = inputFeaturesRef.current;
        const loadOrders = loadOrdersRef.current;
        registerEditMap(
            data.nodeId,
            grammarMaps(grammar)[index] ?? null,
            (table) => layerIdFor({ map: entry }, table),
            async (table, key, id) => featurePositions(
                inputFeatures[autkTableKey(workspace, table)] ?? [],
                (await drawnRowsOf(grammar, workspace, table, index, layerIdFor({ map: entry }, table)))
                    ?? loadOrders[autkTableKey(workspace, table)]?.map,
                key,
                id,
            ),
            workspaceCrsOf(spec?.workspaces)[workspace ?? ''],
        );
        setEditPane((panes ?? []).length > 1
            ? wrapperRef.current?.querySelector<HTMLElement>(`[data-curio-autk-pane="map-${index}"]`) ?? null
            : null);
    };
    // Where each run is listed, under the node's id, as every node's are (#860).
    const { nodeExecProv } = useProvenanceContext();
    // Whether a run has been tried, whether one is under way, and what the last
    // one could not read from its input: the pre-run notice reads these.
    const hasRunRef = useRef(false);
    const runningRef = useRef(false);
    const pendingSpecRef = useRef<{ spec: string; preview: boolean; onlyShown?: boolean } | null>(null);
    // The drawing under way: the node's run trigger (`data.triggerExec`) as it
    // started, and whether a run reached the node while it drew, which takes
    // its outcome away (drawGrammar). Whether it is a redraw for a preview,
    // the signal its work on its databases goes by (autkDbClose `newAutkDb`,
    // `whileItsWorkerLives`), which `cancel` aborts once the drawing is no
    // longer wanted (`supersede`), whether it ended so, saying nothing
    // (`cancelled`), and whether it let the node's last drawing go as it
    // started (`letLastGo`), as one that ends so lets its own go. Whether it
    // still waits for the links to its map tiles (`awaitsTiles`), and whether
    // a stop ended it there (`stopped`, setOutputFromOutside). Whether it told
    // what the node's tags keep, as a drawing does as it draws (`tagsTold`).
    // The file of the stored result it draws as its dataflow opens
    // (`opensWith`, NodeOutput): no run of the node, so it loads nothing on
    // the server, hands nothing on, and leaves the node as it opened. Whether
    // its input brings nothing new here (`onlyShown`, NodeOutput), which what
    // it hands on then says too. On a
    // dashboard, the outputs that name a raster it was told the dataflow no
    // longer has (`gone`, NodeOutput). The sheet a redraw draws in unseen, over
    // the drawing it is to replace (`sheet`), and whether the page shows it now
    // in its place (`shown`).
    type Drawing = {
        trigger: number; overtaken: boolean; preview: boolean; cancel: AbortController; cancelled: boolean;
        letLastGo: boolean; awaitsTiles: boolean; stopped: boolean; tagsTold: boolean; opensWith?: string; gone: string[];
        onlyShown: boolean;
        sheet: HTMLElement | null; shown: boolean;
    };
    const drawingRef = useRef<Drawing | null>(null);
    // A drawing no longer wanted: its node left the page, or a document that
    // will draw in its place waits behind it (drawGrammar). A drawing waiting
    // for the page's WebGPU device ends there (autkMapDevice), one waiting for
    // a database leaves the line, and the end of a database it holds, or that
    // starts for it, begins at once (autkDbClose). What autk-grammar's run
    // has under way then ends as the database's end fails it, or as it would
    // have: Curio does not stop it, and a step under way finishes. The
    // drawing ends once it has, and says nothing, hands nothing on, and keeps
    // no map: the maps it drew go as it ends, as the next run's start would
    // let them go.
    const supersede = (drawing: Drawing | null) => drawing?.cancel.abort();
    // Hands the map a redraw drew to the Map Editor node feeding it, as the
    // page is to show it: until then its tools draw on the map the page shows.
    const registerRedrawn = () => {
        if (editFedRef.current) registerEditedMap(grammarRef.current, specRef.current, panesRef.current);
    };
    // Shows the views of *grammar*, which the redraw *drawing* drew unseen, in
    // the place of the drawing held, which then goes: once they light what a
    // selection names (*lit*), once each map has the map tiles its view needs,
    // or REDRAWN_TILES_WITHIN_MS after, and once the Map Editor node's tools
    // are on it. They lie over the drawing held for the frame they show in, so
    // no frame between is empty.
    const showRedrawn = async (grammar: unknown, drawing: Drawing, lit: Promise<void>) => {
        const { signal } = drawing.cancel;
        await lit;
        await Promise.all(grammarMaps(grammar).map((map) => tilesSettled(map, REDRAWN_TILES_WITHIN_MS, signal)));
        if (!drawing.sheet || signal.aborted || leftPage()) return;
        drawing.shown = true;
        registerRedrawn();
        await mapsShown(grammar);
        showSheet(drawing.sheet);
        await mapsShown(grammar);
        letHeldDrawingGo();
    };
    // When the run that overtook the drawing under way reached the node. The
    // drawing that run asked for starts only once that one has ended, and is
    // the run its entry lists, from then, as a run that overtakes nothing is
    // listed from when it reaches the node (drawGrammar).
    const runReachedRef = useRef<Date | null>(null);
    // A run reaching the node. useRunAll's `triggerLevel` counts the node's
    // `triggerExec` up when the run runs the node, and its `skipExec` when it
    // does not, as a node feeding it failed; UniversalNode's effects, which
    // run after this hook's, react to each.
    //  - A run that runs the node shows it running through
    //    `setOutputFromOutside` just before it sends the node's document. The
    //    count is kept for that send alone (`triggerSendRef`), until this
    //    commit's effects have run: a trigger that sends nothing (a node with
    //    no Play, or no editor) asks for no drawing.
    //  - A run that does not run the node shows why on it, and the drawing
    //    under way gives the node no outcome over that.
    const triggerSeenRef = useRef(data.triggerExec ?? 0);
    const skipSeenRef = useRef(data.skipExec ?? 0);
    const triggerSendRef = useRef<number | null>(null);
    useEffect(() => {
        const trigger = data.triggerExec ?? 0;
        if (trigger > triggerSeenRef.current) {
            triggerSeenRef.current = trigger;
            triggerSendRef.current = trigger;
            queueMicrotask(() => {
                if (triggerSendRef.current === trigger) triggerSendRef.current = null;
            });
        }
        const skip = data.skipExec ?? 0;
        if (skip > skipSeenRef.current) {
            skipSeenRef.current = skip;
            if (drawingRef.current) drawingRef.current.overtaken = true;
        }
    }, [data.triggerExec, data.skipExec]);
    const inputProblemRef = useRef<{ reason: NodeEmptyReason; detail?: string } | null>(null);
    // The notice the body should show now, kept so a container that mounts
    // later (the editor remounting its output pane) gets it too.
    const noticeRef = useRef<{
        reason: NodeEmptyReason;
        words: { title?: string; hint?: string; progress?: readonly string[] };
    } | null>(null);
    const writeNotice = () => {
        const host = wrapperRef.current;
        if (!host || runningRef.current || grammarRef.current != null) return;
        const notice = noticeRef.current;
        if (notice) {
            writeEmptyState(host, notice.reason, notice.words);
        } else if (host.hasAttribute('data-curio-node-empty')) {
            // A notice that no longer applies is not left behind.
            host.replaceChildren();
            clearEmptyState(host);
        }
    };
    const attachWrapper = useCallback((el: HTMLDivElement | null) => {
        wrapperRef.current = el;
        if (el) writeNotice();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);
    // A run that ends on an input it cannot draw names it in the body at once,
    // as the Vega-Lite node does when it prepares its input.
    const showInputProblem = (kind: AutkSpecKind) => {
        const problem = inputProblemRef.current;
        if (!problem) return;
        noticeRef.current = {
            reason: problem.reason,
            words: emptyStateWords(problem.reason, kind, problem.detail),
        };
        writeEmptyState(wrapperRef.current, problem.reason, noticeRef.current.words);
    };

    // The node's status set from outside its own run (UniversalNode): a step of
    // a run on the server among them (`serverOutput`). A document that only
    // loads data runs there as its run here posts it, so its result says what
    // it loaded, as a run here says it, rather than "not run yet" under Done.
    const setOutputFromOutside = (output: NodeOutput) => {
        // A run's trigger shows the node running here just before it sends
        // the node's document (`triggerSendRef`, above). A drawing under way
        // then started before that run, and the drawing the run's document
        // starts gives the node its outcome instead. Any other "running" the
        // node is shown, such as a Play's click on it, takes nothing away.
        // The drawing under way goes on: the run's document ends it once it
        // reaches the node and will draw in its place (drawGrammar), and a
        // run whose document never comes leaves it to draw to its end, as
        // one that ends no run (runGrammar's `handOnRun`).
        const sent = triggerSendRef.current;
        if (output?.code === 'exec' && sent !== null) {
            triggerSendRef.current = null;
            const drawing = drawingRef.current;
            if (drawing && sent > drawing.trigger) {
                drawing.overtaken = true;
                runReachedRef.current = new Date();
            } else {
                runReachedRef.current = null;
            }
        }
        // Any other output from outside ends the node's run without the
        // drawing it asked for: the widgets pass's refusal, a Stop, or what the
        // node showed before given back. No later drawing is that run.
        if (output?.code !== 'exec') runReachedRef.current = null;
        // A Stop, or a failure shown on the node, ends a drawing that waits
        // for the links to its map tiles, which can take the server minutes:
        // it asks no more, and what is shown stays.
        if (output?.code === 'error' && drawingRef.current?.awaitsTiles) {
            drawingRef.current.stopped = true;
            supersede(drawingRef.current);
        }
        const code = isEmptySpecBuffer(nodeState.code) ? data.defaultCode : nodeState.code;
        const loadsData = classifyAutkSpecString(code) === 'data';
        const ran = output?.code === 'exec' || output?.code === 'success' || output?.code === 'error';
        // A run tried, as applyGrammar marks one: no "not run yet" after it.
        if (loadsData && ran) hasRunRef.current = true;
        nodeState.setOutput(output);
        if (!loadsData || !ran) return;
        // The body goes by the document that ran, as after a run here: a node
        // just dropped had none when it mounted.
        setSpecKind('data');
        if (output.code !== 'success') {
            setRunSummary(null);
            return;
        }
        // The notice before a run goes, as a run here empties the body.
        noticeRef.current = null;
        const host = wrapperRef.current;
        if (host?.hasAttribute('data-curio-node-empty')) {
            host.replaceChildren();
            clearEmptyState(host);
        }
        // The document as the node holds it: a chip standing on its own holds
        // its place, as it does where the document's kind is read.
        setRunSummary(describeAutkRun('Loaded', 'table', sectionTablesHandedOn(JSON.parse(withChipPlaceholders(code as string)).data)));
    };

    const runGrammar = async (
        specString: string,
        emit: (o: { code: string; content: string; waits?: boolean }) => void,
        // A draw of the map again, for an edit a Map Editor node feeding it
        // made: it draws, and hands nothing on.
        preview = false,
        // The drawing this is, as drawGrammar keeps it (`drawingRef`).
        drawing: Drawing | null = null,
    ) => {
        // What the run asks for each database with (autkDbClose `newAutkDb`).
        const signal = drawing?.cancel.signal;
        const opensWith = drawing?.opensWith;
        const handOnRun = (output: unknown) => {
            // A drawing no longer wanted (supersede) hands nothing on.
            if (preview || opensWith || signal?.aborted) return;
            // A drawing under way when a run reached the node, which no
            // document of that run replaced, hands on what it drew as rows
            // that end no run: the run ends on its own drawing's hand-on, or
            // on why the node shows that it did not run (drawGrammar).
            const said = {
                ...(drawing?.overtaken ? { endsNoRun: true } : {}), ...(drawing?.onlyShown ? { onlyShown: true } : {}),
            };
            if (Object.keys(said).length > 0) handOn(output, said);
            else handOn(output);
        };
        // The step this run is, which the dataflow keeps what it makes under:
        // none when its input holds rows that no stored output has.
        const ranOn = dataflowId ? storedInputRef(data.input) : null;
        const ran = dataflowId && ranOn !== null ? {
            dataflowId,
            watched,
            step: {
                nodeType: data.nodeType, code: specString, input: ranOn,
                inputSlots: wiredInputSlots(flowEdges ?? [], data.nodeId),
            },
        } : undefined;
        // The checks the run makes of its document before it lets the node's
        // last maps go, which the queue of the node's runs makes too
        // (checkDocument): what they refuse fails the run in their words.
        const checked = await checkDocument(specString);
        // A node that left the page while they ran has no canvas to draw on:
        // its run ends here (see mountedRef).
        if (leftPage()) return;
        if (checked.written !== undefined) {
            setSpecKind(classifyAutkSpec(checked.written));
            setRunSummary(null);
        }
        if (checked.gpuBlocked !== undefined) setGpuBlocked(checked.gpuBlocked);
        if (checked.failed) throw checked.failed.error;
        if (checked.refusal) {
            const { message, told } = checked.refusal;
            emit({ code: 'error', content: message });
            if (told === 'toast') showToast(message, 'error');
            else if (told === 'gpu') showGpuToast(message);
            return;
        }
        // What the node hands on, by one rule for every kind (autkHandOn),
        // read off the document as written: a node that only draws its input
        // hands that input on as it came, and any other its input's tables
        // when it reads them (`handsOnItsInput`), then what it loads and
        // computes.
        const onlyDrawsItsInput = autkOnlyDrawsItsInput(checked.written);
        const handsOnInput = handsOnItsInput(checked.written);
        let spec: any = checked.spec;
        // As its dataflow opens, a map with nothing wired in finds all it
        // draws in its stored result, what its passes wrote too: none runs.
        // What it sees from places (autkPlaces) is asked of it with those
        // passes, whose tables it draws, as when they ran.
        let asSeen = (document: any): any => document;
        if (opensWith && !data.input) {
            const { compute, ...drawn } = spec;
            spec = drawn;
            asSeen = (document) => ({ ...document, compute });
        }
        const grammarModule = checked.grammarModule ?? null;
        const arrangement = checked.arrangement ?? null;

        const nodeId = data.nodeId;
        const hasMaps = spec.map != null;
        const hasPlot = spec.plot != null;
        // A drawing no longer wanted before it starts (supersede) ends here,
        // and leaves the node's last drawing as it is, for the drawing after
        // it to let go as it starts.
        if (signal?.aborted) return;
        if (!preview) handedInputRef.current = null;
        if (arrangement) {
            // The rows of panes the notebook sizes the node's cell by
            // (notebookOutputBox), set as the run starts: the cell can take
            // its new height while the run loads and waits, before its plots
            // are fitted to their panes as it starts to draw.
            setViewRows(Math.max(arrangement.rows, 1));
        }

        // A run lets its node's last drawing go as it starts, before it loads
        // or waits for the page's WebGPU device or its database's place
        // (autkDbClose `MOST_AUTK_DBS`): its interactions, its maps, their
        // view taken first where this draw keeps it, and its grammar, so its
        // plots stop following their elements before this run draws, and
        // what the node's body shows (`letLastDrawingGo`). Each run draws on
        // canvases of its own. A drawing no longer wanted (supersede) once it
        // started let its own maps go as it ended, and one that ended before
        // it drew had none: the views taken then, or as it started, are the
        // ones kept. A redraw for an edit leaves the last drawing on the page
        // instead, and draws over it unseen until it takes its place
        // (`holdLastDrawing`, `showRedrawn`).
        const keepView = keepsView || editFedRef.current;
        const sheet = preview ? holdLastDrawing() : null;
        if (!sheet) letLastDrawingGo(keepView);
        if (drawing) Object.assign(drawing, { letLastGo: true, sheet });
        // What fails the run before it draws, as the checks below do: no
        // grammar is kept, and the node and a toast say why. So does the
        // node's body, as it says why a layer's raster is not drawn: a
        // dashboard's tile says nothing else once the toast is gone. A
        // dashboard's tile whose raster is gone says it there alone, with no
        // toast: its page asks for the raster to be made again (useDashboardRun).
        const rasterGone = () => !!drawing?.gone.length;
        const refuse = (message: string) => {
            grammarRef.current = null;
            specRef.current = null;
            inputProblemRef.current = { reason: 'input-type-rejected', detail: message };
            showInputProblem('render');
            emit({ code: 'error', content: message });
            if (!rasterGone()) showToast(message, 'error');
        };
        // The links to the inputs its maps draw as map tiles come first
        // (autkMapTileLinks): the server can take minutes to prepare an image.
        // Meanwhile the node shows it runs, and a dashboard's tile that it
        // computes. A drawing stopped or no longer wanted ends there, as one
        // whose node left the page does: a new input is drawn at once, in its
        // place (`waits`, UniversalNode).
        tiledDocRef.current = autkMapTilesOnly(spec).length > 0 ? spec : null;
        let tiles = NO_TILES;
        if (autkMapTiles(spec).length > 0) {
            if (drawing) drawing.awaitsTiles = true;
            const asked = await tilesForRun(data.input, spec, {
                read: readInput, held: preview, signal,
                onWait: () => {
                    emit({ code: 'exec', content: '', waits: true });
                    if (dashboardOn && !sheet) writeEmptyState(wrapperRef.current, 'upstream-running');
                },
            });
            if (drawing) drawing.awaitsTiles = false;
            if (asked === null) return;
            if (!sheet) {
                wrapperRef.current?.replaceChildren();
                clearEmptyState(wrapperRef.current);
            }
            if (dashboardOn) drawing?.gone.push(...asked.gone);
            if (asked.problem !== null) {
                refuse(asked.problem);
                return;
            }
            tiles = asked;
        }
        const basemaps = basemapsDrawn(spec, tiles);
        const wrapper = sheet ?? wrapperRef.current;
        // The element each view draws in, in its pane (autkViews layOutPanes).
        let laidOut: LaidOutViews | null = null;
        if (wrapper && arrangement) {
            laidOut = layOutPanes(wrapper, nodeId, arrangement);
            // A drag that only passes over a map, begun on a handle, a
            // node or the pane, leaves the map's view (autkMapPressGuard).
            const disposers = laidOut.canvases.map((canvas) => attachMapPressGuard(canvas));
            if (disposers.length > 0) pickFixCleanupRef.current = () => disposers.forEach((dispose) => dispose());
        }

        // The authored data sources (osm / pbf / csv / json / geojson-from-URL)
        // are the heavy "data component": they run in the backend sandbox via
        // autk-db. Capture them before we touch spec.data: those the node
        // loads there, its sources before compute and, with no compute pass,
        // those after compute after them (loadedSources), and those it runs in
        // the browser once its passes have run (sourcesAfterPasses).
        const specDataSources: any[] = loadedSources(spec);
        const afterPasses: any[] = sourcesAfterPasses(spec);

        // The tables of the node's input its data section's sources read
        // (sectionInputTables): none for a section that reads only what its
        // own sources load. Of them, those a source of it changes
        // (sectionChangedTables), which the section's load hands back as its
        // own.
        const sectionInputs = sectionInputTables(specDataSources);
        const changedTables = new Set(sectionChangedTables(specDataSources));
        const joinedInputs = new Set(sectionInputs
            .map((table) => autkTableKey(table.workspace, table.name))
            .filter((key) => changedTables.has(key)));
        // The document's workspaces, which both loaders set up before the
        // first source, and the OpenStreetMap tables of its own a view reads
        // as OpenStreetMap elements, which both loaders read so.
        const loadOptions = {
            workspaces: Array.isArray(spec.workspaces) ? spec.workspaces : undefined,
            elements: osmElementTables(spec),
        };

        // The input as the tables the document reads (utils/autkInput): each
        // input is `input_<k>`, the layers an input carries keep their own
        // names, and `input_<k>` also names an input of one named layer when
        // the document names it. Upstream geojson
        // is data the browser already holds, so it stays client-side and is NOT
        // sent to the backend. A data-only document reads it only when its data
        // section reads tables of it, which its load then reads in the sandbox.
        let upstreamSources: any[] = [];
        // Those whose features carry their input row, for a document that draws a map.
        let taggedTables: string[] = [];
        // The input's rasters, loaded into the grammar's database by
        // loadGeoTiff (adapters/node/autkRasters), for a document that draws.
        let rasterSources: CurioRasterSource[] = [];
        let preparedInput: PreparedAutkInput | null = null;
        // The input table each table a pass writes holds the rows of (writtenFromRef).
        const writtenFrom: Record<string, string> = {};
        const readsInput = hasMaps || hasPlot || specDataSources.length === 0 || sectionInputs.length > 0;
        // Each layer a map asks an input for is drawn under the name that the
        // input has it by, and one that the input may lack is left out when it
        // is not there, as all are with nothing wired in (withLayersFound).
        let asked = withLayersFound(spec, () => []);
        if (data.input && readsInput) {
            try {
                // A map draws each circle a Map Editor node feeds from that
                // node's input with its edits (mapEditsPreview); a compute
                // step, which draws nothing, reads what it was fed.
                const read = await ((hasMaps || hasPlot) ? readDrawnInput(data.input) : readInput(data.input));
                asked = withLayersFound(spec, (input, workspace) => layersOfInput(read.frames, input, workspace, circlesIn(data.input)));
                spec = asked.spec;
                let prepared = drawnSourcesFrom(read, spec);
                // The new layers a Map Editor node feeding the map makes are
                // drawn on top of its first map, once they have features, but
                // under the layers in its lens: over them, a region drawn to
                // start the lens at would hide what the lens shows.
                const made = newLayerTables(feedsRef.current).filter((table) =>
                    prepared.sources.some((source) => source.outputTableName === table && hasFeatures(source.geojsonObject)));
                const firstMap = mapEntries(spec)[0];
                if (made.length > 0 && firstMap) {
                    const refs: any[] = Array.isArray(firstMap.layerRefs) ? firstMap.layerRefs : [];
                    const missing = made.filter((table) => !refs.some((r: any) => r?.dataRef === table));
                    const inLens = refs.findIndex((r: any) => r?.isLens === true);
                    const top = inLens < 0 ? refs.length : inLens;
                    const drawn = { ...firstMap, layerRefs: [...refs.slice(0, top), ...missing.map((table) => ({ dataRef: table })), ...refs.slice(top)] };
                    spec = { ...spec, map: Array.isArray(spec.map) ? [drawn, ...spec.map.slice(1)] : drawn };
                }
                if ((hasMaps || hasPlot) && prepared.rasters.length > 0) {
                    const resolved = await resolveRasterInputs(prepared.rasters);
                    if (dashboardOn) drawing?.gone.push(...resolved.gone);
                    rasterSources = resolved.sources;
                    if (resolved.problems.length > 0) {
                        prepared = {
                            ...prepared,
                            unusable: [...prepared.unusable, ...resolved.unusable],
                            inputProblem: [prepared.inputProblem, ...resolved.problems].filter(Boolean).join(' '),
                            ...(prepared.sources.length === 0 && rasterSources.length === 0
                                ? { emptyReason: 'input-type-rejected' as NodeEmptyReason, detail: resolved.problems[0] }
                                : {}),
                        };
                    }
                }
                preparedInput = prepared;
                if (prepared.emptyReason && prepared.sources.length === 0 && rasterSources.length === 0) {
                    inputProblemRef.current = { reason: prepared.emptyReason, detail: prepared.detail };
                }
                // An input table a join of the data section writes its columns
                // onto comes back from the section's load as the join made it,
                // a table of the node's own: the input's is not drawn beside it.
                const drawnFromInput = prepared.sources.filter((source) => !joinedInputs.has(tableKeyOf(source)));
                // A table a pass writes from one of the input's holds that
                // table's rows, as autk-db stores them (writtenTables); a
                // render pass's building windows hold none of them. Both by
                // key: a pass reads and writes tables of its own workspace.
                const inputTables = new Set(drawnFromInput.map(tableKeyOf));
                for (const { name, from, holdsRows, workspace } of writtenTables(spec)) {
                    const fromKey = autkTableKey(workspace, from);
                    const root = writtenFrom[fromKey] ?? fromKey;
                    if (holdsRows && inputTables.has(root)) writtenFrom[autkTableKey(workspace, name)] = root;
                }
                const passRoots = new Set(Object.values(writtenFrom));
                const orders: Record<string, LoadOrder> = {};
                const features: Record<string, readonly any[]> = {};
                // A shade pass reads its sun row by row, in their order, which nothing of a map's is laid over.
                const suns = sunsAlone(spec);
                upstreamSources = drawnFromInput.map((source) => {
                    if (suns.has(tableKeyOf(source))) return source;
                    // Each feature a map draws, and each a pass computes over,
                    // carries its input row, read back from what autk-db exported.
                    const loadable = loadableSource(source, { tagRows: hasMaps || passRoots.has(tableKeyOf(source)) });
                    orders[tableKeyOf(source)] = loadable.order;
                    features[tableKeyOf(source)] = (source.geojsonObject as any)?.features ?? [];
                    return loadable.source;
                });
                taggedTables = drawnFromInput.map(tableKeyOf)
                    .filter((table) => hasMaps || passRoots.has(table));
                for (const [name, root] of Object.entries(writtenFrom)) {
                    // A pass's result keeps the rows in the order autk-db
                    // stores them, which a map draws and a plot of it holds.
                    orders[name] = { load: orders[root].map, map: orders[root].map };
                    features[name] = features[root];
                    taggedTables.push(name);
                }
                loadOrdersRef.current = orders;
                inputFeaturesRef.current = features;
            } catch (e) {
                // What the render then cannot find is what gets reported.
                console.warn('[autk-grammar] reading the input failed:', e);
                spec = asked.spec;
            }
        } else {
            spec = asked.spec;
        }
        // A layer asked of an input that may not lack it, and does, fails the
        // run in the words its chip is refused with once the input is read
        // (utils/references/codeReferences).
        if (data.input && asked.missing) {
            const { input, layer, layers } = asked.missing;
            refuse(missingLayerMessage(referenceText(inputReferenceInner(input, undefined, layer)), input, layer, layers));
            return;
        }

        // Key columns a pick or a brush cannot read (utils/autkInput
        // selectFieldsProblem) fail the run before anything is loaded or
        // drawn, as a document with more than one view does.
        const keyProblem = selectFieldsProblem(spec, preparedInput?.sources ?? []);
        if (keyProblem) {
            grammarRef.current = null;
            specRef.current = null;
            emit({ code: 'error', content: keyProblem });
            showToast(keyProblem, 'error');
            return;
        }
        // So does a compute pass over a raster the input brings, as one over a
        // raster of the document's own data is refused above (autkKeyProblem):
        // a pass cannot compute over a raster cell by cell
        // (contracts/autkGrammar autkRasterPassProblem). Each raster is in
        // the workspace it came in, which a pass reads it in.
        const rasterPass = autkRasterPassProblem(
            spec,
            (preparedInput?.rasters ?? []).map((raster) => ({ name: raster.outputTableName, workspace: raster.workspace })),
        );
        if (rasterPass) {
            grammarRef.current = null;
            specRef.current = null;
            emit({ code: 'error', content: rasterPass });
            showToast(rasterPass, 'error');
            return;
        }
        // The tables of the input its data section's sources read are found
        // among the input's, by key, before anything loads. With no
        // input, or with an input that names one it cannot give (a frame with
        // no geometry), nothing arrived to read, and the upstream is what must
        // change, as for a compute step fed nothing. A table the input does
        // not carry fails the run with the words both loaders say.
        if (sectionInputs.length > 0) {
            const carried = new Set((preparedInput?.sources ?? []).map(tableKeyOf));
            const unusable = new Set(preparedInput?.unusable ?? []);
            const absent = sectionInputs.find((table) => !carried.has(autkTableKey(table.workspace, table.name)));
            const nothingArrived = data.input == null || data.input === ''
                || (absent !== undefined && unusable.has(autkTableKey(absent.workspace, absent.name)));
            const refusal = nothingArrived
                ? renderOutcome({ rowsIn: 0, ...(preparedInput?.inputProblem ? { inputProblem: preparedInput.inputProblem } : {}) })
                : null;
            if (refusal || absent) {
                grammarRef.current = null;
                specRef.current = null;
                if (refusal) showInputProblem(classifyAutkSpec(spec));
                const message = refusal ? refusal.message : absent!.missing;
                emit({ code: 'error', content: message, ...(refusal ? { kind: emptyRenderKind(refusal.cause) } : {}) } as any);
                showToast(message, 'error');
                return;
            }
        }

        emit({ code: 'exec', content: '' });
        let summary: string | null = null;
        // What a data or compute run can count about itself, read by the
        // empty-render gate below. Null when the run made no count at all.
        let runCounts: RenderCounts | null = null;
        // Whether `summary` lists what the run produced. An empty list reads
        // "the spec names no tables", which must not follow an empty-render
        // verdict that already said what went wrong.
        let summaryListsItems = false;
        // Each compute pass the run leaves out, in words, which the node says,
        // after each input that its maps draw nothing of.
        const leftOut: string[] = data.input ? asked.unread.map(nothingDrawnOf) : [];
        // Whether the node holds this run's grammar (grammarRef): the last
        // run's maps are gone, so a run that fails before then leaves none.
        let wired = false;
        try {
            // ── Data section → backend sandbox ──────────────────────────────
            // The authored data sources are compiled to autk-db JavaScript and
            // executed in the Node.js sandbox, where the layer array is persisted
            // in DuckDB. The browser only renders. backendRef is the DuckDB
            // artifact reference; backendLayers is set only by the in-browser
            // fallback (sandbox unreachable / source can't run server-side).
            let backendRef: { path: string; dataType: string } | null = null;
            let backendLayers: AutkLayer[] | null = null;

            // The tables of the input the data section reads, as the node
            // reads its input, for the in-browser loader.
            const inputTables = sectionInputs.length > 0 ? preparedInput?.sources ?? [] : [];
            // The section as either loads it: as it is written, but for one
            // that sees from places, whose tables load whole (autkPlaces).
            const section = loadedAlone(asSeen(spec), specDataSources, loadOptions.workspaces);
            const sectionOptions = { ...loadOptions, workspaces: section.workspaces, circles: circlesIn(data.input) };
            if (opensWith && specDataSources.length > 0 && !spec.compute?.length) {
                // Its stored result holds the section's tables, and with an
                // input wired in the input's too, which come from the input.
                const own = new Set(sectionTablesHandedOn(specDataSources));
                backendLayers = (await materializeBackendLayers(null, { path: opensWith, dataType: 'dict' }))
                    .filter((layer) => !data.input || own.has(autkTableKey(layer.workspace, layer.name)));
            } else if (specDataSources.length > 0) {
                const resolvedForBackend = resolveDataSourceUrls({ data: section.sources }, true).data;
                // The load the sandbox runs is the authored data sources, with
                // the document's workspaces and the tables its views read as
                // OpenStreetMap elements, and, for a section that reads tables
                // of the node's input, that input, which the sandbox reads by
                // reference: the DuckDB artifact is a pure function of them, so
                // they are its key. A section that reads none is keyed on its
                // sources alone, and an upstream that runs again reloads only
                // the section that reads it. Of a Data Pool, the sandbox is
                // sent the tabs, whose names the page gave the tables.
                const sentInput = sectionInputs.length > 0 ? tabsAlone(data.input, 'each') : '';
                const cacheKey = sectionInputs.length > 0
                    ? JSON.stringify([resolvedForBackend, sectionOptions, executionInputRef(sentInput)])
                    : JSON.stringify([resolvedForBackend, sectionOptions]);
                // What a node that only loads data tells of its load
                // (`namesItsLoad`). One made before the room named the tab a
                // watcher told nothing, so it is asked for again.
                const told = namesItsLoad && dataflowId && classifyAutkSpec(spec) === 'data'
                    ? { dataflowId, nodeType: data.nodeType, document: specString, circles: circlesIn(data.input) }
                    : undefined;

                if (dataCacheRef.current && dataCacheRef.current.key === cacheKey && (!told || dataCacheRef.current.told)) {
                    backendRef = dataCacheRef.current.ref;
                } else {
                    try {
                        if (!data.jsInterpreter) throw new Error('No JS interpreter available for backend data load.');
                        const code = compileDataSpecToAutkDbJs(resolvedForBackend, sectionOptions);
                        backendRef = await runDataInBackend(data.jsInterpreter, code, data.nodeId, sentInput, told);
                        dataCacheRef.current = { key: cacheKey, ref: backendRef, told: !!told };
                    } catch (e: any) {
                        // Graceful fallback: load the data in-browser (the original
                        // path) so the node still works if the sandbox is down.
                        const backendReason = section.said(e?.message ?? String(e));
                        console.warn('[autk-grammar] backend data load failed; falling back to in-browser AutkDb:', backendReason);
                        const resolvedForFrontend = resolveDataSourceUrls({ data: section.sources }, false).data;
                        dataCacheRef.current = null;
                        try {
                            backendLayers = await loadSpecLayers(
                                { data: resolvedForFrontend, workspaces: section.workspaces }, inputTables,
                                { elements: loadOptions.elements, signal },
                            );
                        } catch (fe: any) {
                            // A run no longer wanted says nothing (supersede).
                            if (isRunCancelled(fe)) throw fe;
                            // Both paths failed. Surface BOTH reasons: the backend
                            // failure is otherwise swallowed here, and the e2e log
                            // capture keeps only console.error/pageerror entries
                            // (never warns), so a recurrence would otherwise show
                            // up as the in-browser loader's opaque error with no
                            // hint at the real (backend) cause.
                            const fallbackReason = section.said(fe?.message ?? String(fe));
                            const combined =
                                `autk data load failed: backend: ${backendReason}; `
                                + `in-browser fallback: ${fallbackReason}`;
                            console.error('[autk-grammar]', combined);
                            throw new Error(combined);
                        }
                    }
                }
            }

            // The layers the data section loaded, in the browser: read back from
            // the sandbox's artifact, or those the in-browser fallback loaded.
            // Self-heal: if the backend ref produced no usable layers (artifact
            // evicted, session changed, or a serialization mismatch), drop the
            // cache and load in-browser so the node draws and computes instead of
            // silently working on nothing. Only applies to the backend-ref path
            // (backendLayers == null means we did not already fall back). Each
            // layer keeps the workspace its source is written in. A buildings layer
            // holds its heights where autk-map and a pass read them, as one of
            // the input does (withReadableHeights); a building with no height
            // holds none, and is as tall as the document uses it (a map's
            // heightsAtUse, a compute step's applyComputeBlocks).
            const loadedLayers = async (): Promise<AutkLayer[]> => {
                let layers: AutkLayer[] = [];
                try {
                    layers = await materializeBackendLayers(backendLayers, backendRef);
                } catch {
                    layers = [];
                }
                if (layers.length === 0 && backendLayers == null) {
                    console.warn('[autk-grammar] backend layers empty/unresolvable; falling back to in-browser AutkDb');
                    dataCacheRef.current = null;
                    const resolvedForFrontend = resolveDataSourceUrls({ data: section.sources }, false).data;
                    layers = await loadSpecLayers(
                        { data: resolvedForFrontend, workspaces: section.workspaces }, inputTables,
                        { elements: loadOptions.elements, signal },
                    );
                }
                return section.broughtBack(layers).map((layer) => (layer.type === 'buildings'
                    ? { ...layer, geojson: withReadableHeights(layer.geojson) }
                    : layer));
            };

            if (hasMaps || hasPlot) {
                // Render node: feed the backend-loaded data in as inline geojson
                // sources (so the grammar engine never re-loads from URL), then run
                // compute/map/plot in the browser. Backend layers are already
                // projected to the workspace CRS (EPSG:3395).
                let dataSectionSources: any[] = [...rasterSources, ...upstreamSources];
                // The sources this node's own data section loaded, as opposed to
                // what arrived from upstream: an empty one is the document's fault.
                let ownSources: any[] = [];
                // Its data section's tables, as the node holds them, which it
                // hands on (autkHandOn `heldTables`).
                let ownLayers: AutkLayer[] = [];
                if (specDataSources.length > 0) {
                    const layers = await loadedLayers();
                    ownLayers = layers;
                    // coordinateFormat must reflect the coordinates as loaded
                    // (autk-db returns layers in the workspace CRS, EPSG:3395
                    // meters): the layers carry a crs stamp set by the loader,
                    // which coordinateFormatOf reads (falling back to the
                    // coordinate-magnitude heuristic). Each goes back into the
                    // workspace it was loaded into, where the grammar's data
                    // adapter loads it.
                    const backendAsSources = layers.filter((l) => l.type !== RASTER_TABLE).map((l) => ({
                        type: 'geojson',
                        geojsonObject: l.geojson,
                        outputTableName: l.name,
                        coordinateFormat: coordinateFormatOf(l.geojson, l.name),
                        ...(l.type && l.type !== 'polygons' ? { layerType: l.type } : {}),
                        ...(l.workspace ? { workspace: l.workspace } : {}),
                    })).map((source) => {
                        // A pick on a mark finds its row by the row the mark carries, which a table of the input has already.
                        if (!markRefsOf(spec).some(({ entry, ref }) => autkTableKey(autkWorkspaceOf(entry), ref.dataRef) === tableKeyOf(source))) return source;
                        taggedTables.push(tableKeyOf(source));
                        return loadableSource(source as any, { tagRows: true }).source as typeof source;
                    });
                    // The raster tables the data section made (a heatmap, a
                    // GeoTIFF), drawn as every raster is (adapters/node/autkRasters),
                    // each in the workspace it was made in. A GeoTIFF too large to
                    // draw is made smaller by its source, known by its key.
                    const geotiffs = new Set(specDataSources
                        .filter((source) => source?.type === 'geotiff')
                        .map((source) => autkTableKey(autkWorkspaceOf(source), source.outputTableName)));
                    const ownRasters = layers.filter((l) => l.type === RASTER_TABLE).map((l) => {
                        const madeBy = geotiffs.has(autkTableKey(l.workspace, l.name)) ? 'geotiff' : 'node';
                        const source = rasterSourceOf(l.name, l.geojson, madeBy);
                        if ('refused' in source) throw new Error(source.refused);
                        return l.workspace ? { ...source, workspace: l.workspace } : source;
                    });
                    ownSources = [...ownRasters, ...backendAsSources];
                    dataSectionSources = [...rasterSources, ...ownRasters, ...upstreamSources, ...backendAsSources];
                }
                // What the document can draw from, counted BEFORE any source is
                // dropped: an empty table still exists, so a ref to it is not a
                // ref to data the dataflow does not produce (that would be rule
                // 1, `no-layers`, blaming the wrong thing). `rows` is undefined
                // when the collection could not be counted. Tables are known by
                // key (tableKeyOf), since two workspaces can hold tables of one
                // name, and each view names a table of its own workspace.
                const tableRows = new Map<string, { rows: number | undefined; own: boolean }>();
                for (const s of dataSectionSources) {
                    if (typeof s?.outputTableName !== 'string' || !s.outputTableName) continue;
                    tableRows.set(tableKeyOf(s), {
                        // A raster's rows are its cells.
                        rows: isCurioRasterSource(s) ? s.cells : featureCount(s.geojsonObject),
                        own: ownSources.includes(s),
                    });
                }
                // Tables the document reads from its input that the input could
                // not provide (a DataFrame with no geometry column, a refused
                // input type) are known zeros from upstream: the verdict blames
                // the upstream and says why, instead of calling the ref one to
                // data the dataflow does not produce, or its table empty.
                const refusedTables = new Set<string>();
                if (preparedInput?.inputProblem) {
                    const own = new Set(ownTableNames(spec));
                    const unusable = new Set(preparedInput.unusable);
                    const refused = preparedInput.sources.length === 0;
                    for (const ref of documentTableRefs(spec)) {
                        if (tableRows.has(ref) || own.has(ref)) continue;
                        if (!refused && !unusable.has(ref)) continue;
                        tableRows.set(ref, { rows: 0, own: false });
                        refusedTables.add(ref);
                    }
                }
                // A table a compute pass of the document writes is a table this
                // node has: it holds the rows of the table the pass computes
                // over, and is this node's own when that one is. In pass order,
                // so one written from another's holds its rows too. By key:
                // a pass reads and writes tables of its own workspace. A
                // render pass's building windows are counted as the buildings'
                // rows: there are none when there are no buildings. The
                // buildings an impact pass counts are those of either city.
                const written = writtenTables(spec);
                for (const { name, from, also = [], workspace } of written) {
                    const sources = [from, ...also].flatMap((table) => tableRows.get(autkTableKey(workspace, table)) ?? []);
                    const source = sources.find(({ rows }) => typeof rows === 'number' && rows > 0) ?? sources[0];
                    if (source) tableRows.set(autkTableKey(workspace, name), { ...source });
                }
                // A table a source after compute makes (a heatmap, a SQL
                // query's table, a table it loads) is one this node has too,
                // made by the grammar's run once the passes have run, so its
                // rows are not known before the run, which names a table that
                // is not there.
                const madeAfterPasses = new Set(requestedLayerTables(afterPasses));
                for (const key of madeAfterPasses) {
                    if (!tableRows.has(key)) tableRows.set(key, { rows: undefined, own: true });
                }
                // Each map's trips (`flowData`) go to autk-db as a table of
                // their own, from the rows of the table the document names:
                // one the node holds as GeoJSON, else one of the input with no
                // geometry (utils/autkInput tripsForMaps). The rows of a table
                // a source after compute makes are not known yet.
                const trips = tripsForMaps(spec, (key) => {
                    if (madeAfterPasses.has(key)) return undefined;
                    const held = dataSectionSources.filter((s) => s?.type === 'geojson' && tableKeyOf(s) === key).pop();
                    if (!held) return preparedInput?.trips?.get(key);
                    const features: any[] = Array.isArray(held.geojsonObject?.features) ? held.geojsonObject.features : [];
                    return features.map((feature) => feature?.properties ?? {});
                }, [...tableRows.keys(), ...documentTableRefs(spec), ...madeTables(spec)]);
                spec = trips.spec;
                // autk-db's loadGeojson throws on an empty FeatureCollection. Two
                // consequences for sparse data (e.g. a PBF area with no parks, or a
                // join that empties a layer):
                //   1. an empty geojson source must be dropped before grammar.run,
                //   2. a map/plot ref to a table that is empty, or that an upstream
                //      node already dropped, so it never arrives here, dangles and
                //      fails grammar.run with "Table <name> not found".
                // Drop empty sources, then keep only refs that point at a table this
                // node can actually create: layers with data render; empty/absent
                // ones contribute nothing. Each drop is
                // logged, since a silently stripped layer otherwise reads as a
                // blank map. A collection that cannot be counted cannot be loaded
                // either, so it is dropped too; its count above stays unknown.
                const emptySources = dataSectionSources.filter(
                    (s: any) => s?.type === 'geojson' && !hasFeatures(s?.geojsonObject),
                );
                if (emptySources.length > 0) {
                    console.warn(
                        '[autk-grammar] dropping empty geojson source(s): '
                        + emptySources.map((s: any) => s?.outputTableName ?? '(unnamed)').join(', '),
                    );
                    dataSectionSources = dataSectionSources.filter(
                        (s: any) => !emptySources.includes(s),
                    );
                }
                // What autk-db loads (utils/autkInput tablesToLoad): of the
                // input's tables, those the document names, and every table
                // its own data section loaded; first, the surface of each OSM
                // load a table it names is a layer of (#886). The counts above
                // cover every table at hand, so the verdict below tells a
                // misnamed table apart from data the input does not bring.
                const handed = tablesToLoad(dataSectionSources, spec, ownSources);
                // A building with no height is as tall as the document uses
                // it: the default height above its base in a table a map layer
                // draws or a pass reads, none in one a layer with
                // buildingsZeroHeight draws, which autk-map raises at random,
                // and as it came in a table only a plot reads (utils/autkInput
                // heightsAtUse). On a 1 cm grid, so autk-db's second clip of
                // these already clipped layers holds (see utils/geoPrecision).
                // The sources after compute follow them as the document writes
                // them, their file URLs resolved for the browser: the grammar's
                // run phases them itself, after its passes. What the document
                // sees from places (autkPlaces) has its tables whole, a line
                // around them loaded first, in a system in metres. A table
                // whose rows a map reads as given is not put on the grid. A
                // shade pass's sun has no shape, and autk-db empties such a
                // table once its workspace has an extent: it goes before them.
                const uses = heightUses(spec);
                const asGiven = rowsAsGiven(spec);
                const workspaces = workspacesForPlaces(asSeen(spec), handed);
                const suns = sunsAlone(spec);
                const isSun = (source: any) => suns.has(tableKeyOf(source));
                spec = {
                    ...spec,
                    ...(workspaces ? { workspaces } : {}),
                    data: [
                        ...handed.filter(isSun),
                        ...await areaLines(asSeen(spec), handed),
                        ...handed.filter((source) => !isSun(source))
                            .map((source) => (asGiven.has(tableKeyOf(source)) ? source : snapSourceToGrid(heightsAtUse(source, uses)))),
                        ...trips.sources,
                        ...resolveDataSourceUrls({ data: afterPasses }, false).data,
                    ],
                };
                // The CRS each workspace of the run keeps its tables in.
                const crsOf = workspaceCrsOf(workspaces);
                if (dataSectionSources.length === 0 && !basemaps.draws.includes(true)) {
                    console.warn(
                        '[autk-grammar] render node has no data sources left: the '
                        + 'grammar engine will produce no data context and the '
                        + 'map/plot will render blank. Check the upstream nodes.',
                    );
                }
                // dev/136: what this render ASKED for, before any resolution
                // drops a thing. A dropped layerRef used to leave a
                // console.warn as its only trace, so a map whose every ref was
                // dropped rendered a grey canvas under a green "Done". Each is
                // a table of its own map's or plot's workspace, by key. Each
                // view is known by its place in the document as written, which
                // names the element it draws in (autkViews viewTargets).
                let maps = mapEntries(spec).map((entry, index) => ({ index, entry }));
                let plots = plotEntries(spec).map((entry, index) => ({ index, entry }));
                const refsOf = (entry: any): any[] => (Array.isArray(entry?.layerRefs) ? entry.layerRefs : []);
                const mapRefKey = (entry: any, r: any) => autkTableKey(autkWorkspaceOf(entry), r.dataRef);
                const plotTableKey = (entry: any, table: string) => autkTableKey(autkWorkspaceOf(entry), table);
                const requestedRefs: string[] = [
                    ...maps.flatMap(({ entry }) => refsOf(entry)
                        .filter((r: any) => typeof r?.dataRef === 'string' && !!r.dataRef)
                        .map((r: any) => mapRefKey(entry, r))),
                    ...plots.filter(({ entry }) => entry?.dataRef)
                        .map(({ entry }) => plotTableKey(entry, String(entry.dataRef))),
                ];
                // Every table this node holds, empty ones included, is what the
                // document could have named; only the non-empty ones can be
                // handed to the grammar.
                const knownNames = new Set<string>(tableRows.keys());
                const availableRefs: string[] = [...knownNames];
                if (knownNames.size > 0) {
                    const availableNames = new Set<string>(
                        dataSectionSources
                            .filter((s: any) => s?.outputTableName)
                            .map(tableKeyOf),
                    );
                    // The grammar's run reads each table a pass names from
                    // autk-db, which holds none without rows: a pass over one
                    // does not run, and a render layer of one, which would
                    // draw nothing, is left out of its pass (passesAtHand). A
                    // pass that runs writes its table, in its own workspace.
                    if (Array.isArray(spec.compute)) {
                        const passes = passesAtHand(spec.compute, knownNames, availableNames, {
                            leftOut, unusable: refusedTables, problem: preparedInput?.inputProblem,
                        });
                        for (const { name, workspace } of writtenTables({ compute: passes })) {
                            availableNames.add(autkTableKey(workspace, name));
                        }
                        spec = { ...spec, compute: passes };
                    }
                    // So does a source after compute, once they have run.
                    for (const key of madeAfterPasses) availableNames.add(key);
                    maps = maps.map(({ index, entry }) => {
                        if (!Array.isArray(entry?.layerRefs)) return { index, entry };
                        const dangling = entry.layerRefs.filter(
                            (r: any) => r?.dataRef && !knownNames.has(mapRefKey(entry, r)),
                        );
                        const empty = entry.layerRefs.filter(
                            (r: any) => r?.dataRef && knownNames.has(mapRefKey(entry, r))
                                && !availableNames.has(mapRefKey(entry, r)),
                        );
                        if (dangling.length > 0) {
                            console.warn(
                                '[autk-grammar] dropping map layerRef(s) to unavailable table(s): '
                                + dangling.map((r: any) => mapRefKey(entry, r)).join(', ')
                                + ' - available: ' + [...availableNames].join(', '),
                            );
                        }
                        if (empty.length > 0) {
                            console.warn(
                                '[autk-grammar] dropping map layerRef(s) to empty table(s): '
                                + empty.map((r: any) => mapRefKey(entry, r)).join(', '),
                            );
                        }
                        if (dangling.length === 0 && empty.length === 0) return { index, entry };
                        return {
                            index,
                            entry: {
                                ...entry,
                                layerRefs: entry.layerRefs.filter((r: any) => !dangling.includes(r) && !empty.includes(r)),
                            },
                        };
                    });
                    // A map whose camera stands at a row of a table that has
                    // none here has nowhere to stand, which fails the run.
                    for (const { entry } of maps) {
                        const places = entry?.camera?.standAt;
                        if (typeof places?.dataRef !== 'string') continue;
                        const key = mapRefKey(entry, places);
                        if (!knownNames.has(key) || availableNames.has(key)) continue;
                        const why = refusedTables.has(key) ? `cannot be read. ${preparedInput?.inputProblem ?? ''}` : 'has no rows.';
                        throw new Error(`The map's camera stands at a row of ${key}, which ${why}`.trim());
                    }
                    // A lens that starts at such a table, or at one with no
                    // shape, has no place, and is left out with the layers in
                    // it, which the node says.
                    maps = maps.map((view) => {
                        const { lens } = view.entry ?? {};
                        if (typeof lens?.dataRef !== 'string' || lens.isSkip) return view;
                        const key = mapRefKey(view.entry, lens);
                        const held = dataSectionSources.find((source: any) => tableKeyOf(source) === key);
                        const isBare = held?.type === 'geojson' && !held.geojsonObject.features.some(hasCorner);
                        if (!knownNames.has(key) || (availableNames.has(key) && !isBare)) return view;
                        const why = refusedTables.has(key) ? `cannot be read. ${preparedInput?.inputProblem ?? ''}`
                            : isBare ? 'has no row with a shape.' : 'has no rows.';
                        leftOut.push(`The map has no lens: ${key}, where it starts, ${why}`.trim());
                        return { ...view, entry: { ...view.entry, lens: { ...lens, isSkip: true } } };
                    });
                    // A plot bound to an unavailable layer has nothing to draw:
                    // drop it rather than fail resolving the missing table.
                    plots = plots.filter(({ entry }) => {
                        const unavailable = (entry.dataRef && !availableNames.has(plotTableKey(entry, entry.dataRef)))
                            || (entry.mapRef && !availableNames.has(plotTableKey(entry, entry.mapRef)));
                        if (unavailable) {
                            console.warn(
                                '[autk-grammar] dropping plot bound to unavailable table: '
                                + plotTableKey(entry, entry.dataRef ?? entry.mapRef)
                                + ' - available: ' + [...availableNames].join(', '),
                            );
                        }
                        return !unavailable;
                    });
                }
                // A map left with no layer to draw, and no basemap that draws
                // without one (autkMapTiles `basemapsDrawn`), draws nothing: it
                // is left out, as a plot of no table is, and its pane stays
                // empty. A map that shared its lens has it still (autkMapLens).
                const drawable = maps.filter(({ index, entry }) => refsOf(entry).length > 0 || basemaps.draws[index]);
                const lenses = lensKeys(drawable);
                maps = lensesAtHand(drawable, maps.map(({ entry }) => entry));
                // The document the grammar runs holds the views it draws, one
                // object for one view of a kind, and the links between them:
                // a link to a view or a layer left out is left out too, which
                // the grammar would refuse (autkViews linksAtHand).
                const asWritten = (views: Array<{ entry: any }>) =>
                    (views.length === 0 ? undefined : views.length === 1 ? views[0].entry : views.map(({ entry }) => entry));
                {
                    const { map: _map, plot: _plot, links: _links, ...rest } = spec;
                    const drawn: any = { ...rest };
                    if (maps.length > 0) drawn.map = asWritten(maps);
                    if (plots.length > 0) drawn.plot = asWritten(plots);
                    const links = linksAtHand({ ...drawn, links: spec.links });
                    if (Array.isArray(spec.links) && links.length < spec.links.length) {
                        console.warn('[autk-grammar] dropping link(s) to a view or layer left out: '
                            + JSON.stringify(spec.links.filter((link: any) => !links.includes(link))));
                    }
                    if (links.length > 0) drawn.links = links;
                    spec = drawn;
                }
                // Why the maps go without an image whose files this reader may
                // not see, or whose raster is gone: the node's error when
                // nothing else of the document draws, else said once it has
                // drawn.
                const unread = [...tiles.unread.values()];
                if (unread.length > 0 && maps.length === 0 && plots.length === 0) {
                    refuse(unread.join(' '));
                    return;
                }
                // The refs that name a table this node holds, whether or not it
                // had rows: what the document resolved against, and what its
                // row counts are read from.
                const resolvedRefs = [...new Set(requestedRefs)].filter((r) => knownNames.has(r));
                const resolvedRows = resolvedRefs.map((r) => tableRows.get(r)!);
                const ownRows = resolvedRows.filter((t) => t.own);

                // dev/136: did this map/plot actually draw? The layers that
                // resolved are what there was to draw FROM, so an empty set is
                // an empty render, reported rather than warned about. A ref to
                // an EMPTY table resolved; its zero rows are what `rowsIn` and
                // `sourceRows` report instead. The layers handed to the grammar
                // are what it drew, and the gap is what the partial note names.
                // autk-grammar's run() returns nothing, so there is no
                // drawn-mark count, and nothing here depends on the run: an empty
                // verdict is reached before it, so the grammar is never handed a
                // plot with no data context to fail on.
                const layersResolved = requestedRefs.filter((r) => knownNames.has(r)).length
                    + plots.filter(({ entry }) => !entry?.dataRef).length;
                const layersDrawn = maps.reduce((sum, { entry }) => sum + refsOf(entry).length, 0) + plots.length;
                // A table a source after compute makes has no rows known yet, which is no empty table.
                const emptyRefs = requestedRefs.filter((r) => {
                    const table = tableRows.get(r);
                    return !!table && !refusedTables.has(r) && !madeAfterPasses.has(r)
                        && !(typeof table.rows === 'number' && table.rows > 0);
                });
                const renderCounts = countedWithBasemaps({
                    layersRequested: requestedRefs.length,
                    layersResolved,
                    layersDrawn,
                    requestedRefs,
                    availableRefs,
                    emptyRefs,
                    rowRefs: [...new Set((preparedInput?.sources ?? []).filter((s) => (featureCount(s.geojsonObject) ?? 0) > 0).map(tableKeyOf))],
                    refusedRefs: requestedRefs.filter((r) => refusedTables.has(r)),
                    // A table named while none is at hand is a known zero:
                    // nothing arrived and nothing was loaded. Otherwise no
                    // claim when the document names no table to count.
                    rowsIn: knownNames.size === 0 && requestedRefs.length > 0
                        ? 0
                        : resolvedRows.length > 0
                            ? totalCount(resolvedRows.map((t) => t.rows))
                            : undefined,
                    sourceRows: ownRows.length > 0
                        ? totalCount(ownRows.map((t) => t.rows))
                        : undefined,
                    ...(preparedInput?.inputProblem ? { inputProblem: preparedInput.inputProblem } : {}),
                }, basemaps);
                const outcome = renderOutcome(renderCounts);
                if (outcome.empty) {
                    grammarRef.current = null;
                    specRef.current = null;
                    if (rasterGone()) {
                        inputProblemRef.current ??= { reason: 'input-type-rejected', detail: preparedInput?.inputProblem };
                    }
                    showInputProblem('render');
                    emit({ code: 'error', content: outcome.message,
                           kind: emptyRenderKind(outcome.cause) } as any);
                    if (!rasterGone()) showToast(outcome.message, 'error');
                    return;
                }
                // A basemap draws with no table at all, and no pass runs then.
                if (spec.data.length === 0 && Array.isArray(spec.compute)) noPassRuns(spec.compute, leftOut);

                // Each plot the document did not size fills its own pane (see
                // utils/autkPlotSizing): at the pane's width, which autk-plot
                // follows (width 'auto'), and at the pane's height, measured
                // as the run starts to draw, once it has its place, because
                // the node can be resized while its data loads and it waits.
                let plotPanes: Array<HTMLElement | null> = [];
                let plotsFitted = false;
                const fitPlots = () => {
                    if (plotsFitted) return;
                    plotsFitted = true;
                    plotPanes = plots.map(({ index }) => laidOut?.element('plot', index) ?? null);
                    if (plots.length === 0) return;
                    const fitted = plotEntries(spec).map((plot, at) => {
                        const pane = plotPanes[at];
                        return pane ? fitPlotToPane(plot, pane.clientHeight) : plot;
                    });
                    spec = { ...spec, plot: fitted.length === 1 ? fitted[0] : fitted };
                };
                // Each view the run keeps draws in its element, named by its
                // place in the document as written: one of a kind by its id,
                // several by a list in the grammar's order.
                const targets = viewTargets(nodeId, {
                    maps: maps.map(({ index }) => index),
                    plots: plots.map(({ index }) => index),
                });

                // The map draws its layers as the document writes them: a layer
                // in its scenario's color writes that box's color through its
                // chip, resolved before the run (utils/references/codeReferences).
                // Every raster draws each cell that has a value opaque, and a
                // base-map layer the map lists after a raster draws over it.
                spec = withLayersOverRasters(withOpaqueRasters(spec));

                const { AutkGrammar, applyCamera, arrangeViews, enterWorkspace, playCameraMotion } = grammarModule!;
                // A run that draws a map has the page's WebGPU device, or the
                // browser's refusal of it, before it asks for its database's
                // place: while it waits for the device it holds no place
                // (autkMapDevice).
                if (maps.length > 0) await awaitMapDevice(signal);
                // Autark's geometry, which says whether the run needs autk-db
                // (autkDrawnDirectly), stands in for it when it does not, and
                // places the tiles selected again on a map (below).
                const core = await import('@urban-toolkit/autk-core');
                // A node that left the page while its data loaded has no
                // canvas to draw on: its run ends here (see mountedRef).
                if (leftPage()) return;
                const why = whyDatabase(spec, onlyDrawsItsInput, core);
                // A fresh grammar and a fresh database per attempt: a DuckDB
                // worker that failed to fetch the spatial extension keeps that
                // state, so only a new one can succeed (#318).
                const drawsRasters = (spec.data as any[]).some(isCurioRasterSource);
                const computes = Array.isArray(spec.compute) && spec.compute.length > 0;
                // Each table a source after compute made, which a node that
                // hands on what it loads and computes hands on: read back from
                // the run's database by its key as the run ends, before
                // anything else reads the database or it closes.
                // A read that fails is named as a compute step names it
                // (autkHandOn `computeFailure`), and fails the run below once
                // its maps are drawn.
                const handsOnWhatItMakes = !preview && !opensWith && !onlyDrawsItsInput;
                let readBacks = new Map<string, HandOnTable>();
                let readBackFailure = null as string | null;
                const readAfterCompute = async (db: any): Promise<void> => {
                    // Each attempt of the run reads anew (withExtensionRetry).
                    readBackFailure = null;
                    try {
                        readBacks = await readBackAfterCompute(db, enterWorkspace, afterPasses, crsOf);
                    } catch (e) {
                        readBacks = new Map();
                        readBackFailure = computeFailure('compute', e);
                    }
                };
                // A window resize while the run loads sizes its maps with
                // autk-map's own listener of each, added after this one. The
                // grammar lists a map in its `maps` once its layers and its
                // terrain are loaded and fit, so a listed map in terrain mode
                // that draws at another size than its canvas as the resize
                // comes is sized after its fit: the run's maps in terrain
                // mode are fit again as it ends (sizeMapsToCanvas). A resize
                // that leaves each such map at its size changes no fit.
                let attempt: unknown = null;
                let resizedWhileLoading = false;
                const onResizeWhileLoading = () => {
                    if (grammarMaps(attempt).some((map) => map?._terrainRenderPath && sizedOffCanvas(map))) resizedWhileLoading = true;
                };
                window.addEventListener('resize', onResizeWhileLoading);
                const { grammar, database } = await withExtensionRetry(async () => {
                    // The run goes on a database of the node's own, which the
                    // node ends whether the run ends or fails (autkDbClose
                    // runDatabase): the grammar's data adapter is handed it
                    // wherever the run gives it none. The page gives it a
                    // place once it has one (autkDbClose `MOST_AUTK_DBS`), and
                    // the run starts to draw then. Its awaits on the database
                    // fail once the database's DuckDB-Wasm worker fails, in
                    // the words of its `error` event, at once when the worker
                    // owed them an answer, else at their next request, rather
                    // than wait for ever, and once the drawing is no longer
                    // wanted (supersede) the database ends at once, and the
                    // run ends as one stopped once they have settled
                    // (autkDbClose `whileItsWorkerLives`). A run that only
                    // draws layers autk-db would hand back as they are goes
                    // on them in memory, and takes no place: it waits for the
                    // page to show that the node runs instead (`runShown`),
                    // but for a redraw, which the node says nothing of.
                    const database = runDatabase(why === null ? async () => new LayersInMemory(core) : newAutkDb, signal);
                    let g: InstanceType<typeof AutkGrammar> | null = null;
                    try {
                        if (why !== null) await database.waitForPlace();
                        else if (!preview) await runShown(signal);
                        fitPlots();
                        g = new AutkGrammar(targets, {
                            // A raster loads into it too (autkRasters), entering its
                            // workspace when the document keeps tables in more than
                            // the default one (autkUsesWorkspaces). Each table it
                            // sees from places is counted once loaded (autkPlaces),
                            // and a layer too large to draw or to load is said to
                            // be (autkDrawnDirectly).
                            wrapDataAdapter: (adapter) => database.handedTo(sayingWhatIsTooLarge(countedLoads(drawsRasters
                                ? withRasterSources(adapter, autkUsesWorkspaces(spec) ? enterWorkspace : undefined)
                                : adapter, asSeen(spec)), spec, why, core)),
                            // Each pass the run computes is checked, as a compute
                            // step's is (autkComputeScopes): one the GPU refuses
                            // fails the run, named by the table it writes. It
                            // runs on the run's database, and reads a fromFeature
                            // table as the GeoJSON the node handed the run, from the
                            // cache of the grammar's own data adapter, which the
                            // grammar wires to the compute adapter it wraps.
                            ...(computes ? { wrapComputeAdapter: checkedPasses } : {}),
                        });
                        // A resize from now on reads this attempt's maps, and a
                        // mark a failed attempt's maps got does not carry over.
                        attempt = g;
                        resizedWhileLoading = false;
                        await database.whileItsWorkerLives(runWithTiles(g, spec, tiles));
                        if (handsOnWhatItMakes && afterPasses.length > 0) {
                            await database.whileItsWorkerLives(readAfterCompute(database.db));
                        }
                    } catch (err) {
                        // A failed attempt ends its database, or gives back
                        // the place it waited for, then the maps it made,
                        // which no node keeps.
                        database.close();
                        if (g) destroyFailedGrammar(g);
                        throw err;
                    }
                    return { grammar: g, database };
                }).finally(() => window.removeEventListener('resize', onResizeWhileLoading));
                // The node keeps the grammar's maps, handed over first, so they
                // are destroyed with the next run or the node even if a step
                // below fails, and with them the grammar let go. Until then
                // their map tiles are kept open past the hours a link lasts.
                const destroyMaps = trackMaps(grammar);
                const closeTiles = keepTilesOpen(grammar, spec, tiles, reportMapProblem);
                destroyMapsRef.current = () => {
                    closeTiles();
                    destroyMaps();
                };
                // What the run's maps were handed of each table, kept with the
                // node (drawnRef), which a pick and a highlight read. The run
                // has read all it needs of its database, which ends now, and
                // with it its DuckDB worker, before anything waits on the
                // page (autkDbClose).
                let drawnTables: ReturnType<typeof drawnTablesOf>;
                let marks: MarkLayer[];
                try {
                    drawnTables = drawnTablesOf(grammar, spec);
                    marks = markLayersOf(grammar, spec);
                } finally {
                    database.close();
                }
                // A node that left the page while they were made destroys them
                // now, and its run ends there.
                if (leftPage()) {
                    destroyLastMaps();
                    return;
                }
                // The key the grammar knows each view it drew by, from the
                // panes of the document it ran.
                const panes = arrangeViews(spec).panes;
                // A raster autk-map cannot color, by a scheme it does not know,
                // fails the run, saying why, and no node keeps its maps.
                try {
                    colorRasters(grammar);
                } catch (err) {
                    destroyLastMaps();
                    throw err;
                }
                // Each map is framed on its layers and the map tiles this draw
                // selects on it again, then turned by the camera
                // its own entry writes, through the grammar's applyCamera,
                // and plays its camera's tour from there, through the
                // grammar's playCameraMotion (autkMapView). What fails later,
                // on a map's R key or once a hidden map is shown, is told to
                // the person (reportMapProblem).
                attachSpecCameras(grammar, spec, applyCamera, playCameraMotion);
                if (!preview) letTaggedTilesStay(grammar, spec, panes);
                // The tiles the tags put back, while each map has the click its
                // document gives it: a Map Editor node at work takes it below.
                const { tags, putBack, shown } = tilesBackOn(grammar, spec, panes);
                try {
                    // The node's resize may have come while the run loaded,
                    // when it saw only the last run's maps: each map of this
                    // run is sized to its canvas before its view is set, and
                    // a map in terrain mode whose fit may be for another size
                    // is marked to be fit again (autkMapView).
                    sizeMapsToCanvas(grammar, resizedWhileLoading);
                    for (const { map, numbers } of shown) {
                        const drawn = grammarMaps(grammar)[map.index];
                        showsTilesIn(drawn, core.reprojectBounds(tilesBounds(numbers, map.zoom), 'EPSG:4326', drawn.workspaceCrs));
                    }
                    // The drawing a redraw is to replace still has its view.
                    const held = heldDrawingRef.current;
                    if (held) keptViewsRef.current = mapViews(held.grammar, held.panes);
                    if (keepView && keptViewsRef.current) keepMapViews(grammar, keptViewsRef.current, panes, reportMapProblem);
                    else frameMaps(grammar, reportMapProblem);
                } catch (err) {
                    // A map that cannot be framed and turned by its camera
                    // fails the run, saying why, and no node keeps its maps.
                    destroyLastMaps();
                    throw new Error(`The map could not be framed and turned by its camera: ${describeError(err)}`);
                }
                // Each lens is where a person left it, unless the document now
                // starts it elsewhere (autkMapLens).
                putLensesBack(grammar, lenses, lensesLeftRef.current);
                if (editFedRef.current) {
                    // What was set on each layer through the map's menu, the
                    // layer a Map Editor node shows alone and the layer its
                    // action works on, kept across the draw, on the map the
                    // Map Editor node edits: the map its edge names, else the
                    // node's first (registerEditedMap).
                    const editIndex = editIndexOf(panes);
                    const shownMap = grammarMaps(grammar)[editIndex];
                    const held = heldDrawingRef.current;
                    restoreMapLayers(shownMap, held ? snapshotMapLayers(held.grammar, editIndexOf(held.panes)) : savedLayersRef.current);
                    if (soloRef.current) showAsEditsAsk(shownMap, { map: mapEntries(spec)[editIndex] }, null, soloRef.current.before);
                    if (!drawing?.sheet) registerEditedMap(grammar, spec, panes);
                }
                savedLayersRef.current = null;
                // autk-plot's SVG is inline, so it sits on a line of text whose
                // descender space overflows a pane the plot exactly fills, and
                // brings the scrollbars back. As a block it fits.
                for (const pane of plotPanes) {
                    for (const child of Array.from(pane?.children ?? [])) {
                        if (child.tagName.toLowerCase() === 'svg') (child as SVGElement).style.display = 'block';
                    }
                }

                // Store for interaction effects
                grammarRef.current = grammar;
                specRef.current    = spec;
                wired = true;
                panesRef.current   = panes;
                drawnRef.current   = { grammar, tagged: new Set(taggedTables), tables: drawnTables, marks, rows: new Map() };
                writtenFromRef.current = writtenFrom;

                // Grammar → Curio: forward map-picking and plot-selection events to
                // the Curio interaction bus so connected nodes (data-pool, Vega) react.
                // Guard against older package versions that pre-date the interactions API.
                if (grammar.interactions) {
                    // Each pick or brush is read in the view that made it,
                    // which autk-grammar names (`mapId`, `plotId`; autkViews):
                    // the layer it is on, so a downstream Data Pool can target
                    // the right layer in a multi-layer wrapper (otherwise the
                    // pool's legacy path operates on data[0] and a brush on,
                    // say, roads ends up marking surface features), the
                    // workspace of that layer's table, and the key columns the
                    // view names its rows by, if any (selectFields). A picked
                    // map layer is the one the pick names (`pickOn`), by its
                    // id on the map; a plot's source is its dataRef.
                    const sendInteraction = (
                        selection: number[],
                        layerRef: string | undefined,
                        view: DrawnView,
                        order: number[] | null | undefined,
                        layerId?: string,
                    ) => {
                        // Rows of the input, not positions in what was drawn.
                        const rows = selection.map((position) => inputRow(position, order));
                        // A view that names its key columns sends their values,
                        // as a Vega-Lite point select over fields does (#847), so
                        // a chart over other rows finds the ones they name. A
                        // pick on rows that hold none selects nothing.
                        const fields = selectFieldsOf(view.kind === 'map' ? pickedRef(view.entry, layerRef, layerId) : view.entry);
                        const workspace = autkWorkspaceOf(view.entry);
                        const data = fields && layerRef
                            ? keyValues(rows, inputFeaturesRef.current[autkTableKey(workspace, layerRef)] ?? [], fields)
                            : rows;
                        personPicked(view);
                        sendOwnSelection({
                            [EDIT_SELECTION]: {
                                type: data.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
                                data,
                                priority: 1,
                                source: NodeType.AUTK_GRAMMAR,
                                // A table a pass wrote holds the rows of the
                                // input table it is computed from: named so.
                                layerRef: rowsTableOf(layerRef, workspace),
                            },
                        }, view);
                    };
                    const emitInteraction = (
                        selection: number[],
                        layerRef: string | undefined,
                        view: DrawnView,
                        layerId?: string,
                    ) => {
                        // A pick names positions in the layer as its map drew
                        // it, and a brush positions in the table the plot holds,
                        // which for a table a pass wrote is what the pass kept,
                        // each a table of the view's workspace. A pick of marks
                        // names their rows, each once.
                        const workspace = autkWorkspaceOf(view.entry);
                        const picked = layerRef && view.kind === 'map'
                            ? marksDrawnOf(grammar, view.index, autkTableKey(workspace, layerRef)).find(({ id }) => id === layerId)
                            : undefined;
                        if (picked) {
                            sendInteraction([...new Set(selection.flatMap((mark) => picked.rows[mark] ?? []))], layerRef, view, null, layerId);
                            return;
                        }
                        const loaded = layerRef
                            ? loadOrdersRef.current[autkTableKey(workspace, layerRef)]?.[view.kind === 'map' ? 'map' : 'load']
                            : null;
                        const drawn = !layerRef ? null
                            : view.kind === 'map' ? drawnRowsOf(grammar, workspace, layerRef, view.index)
                                : writtenRowsOf(grammar, layerRef, workspace);
                        if (!drawn) {
                            sendInteraction(selection, layerRef, view, loaded, layerId);
                            return;
                        }
                        void drawn.then((order) => {
                            // A view drawn again since shows none of this selection.
                            if (grammarRef.current !== grammar) return;
                            sendInteraction(selection, layerRef, view, order ?? loaded, layerId);
                        });
                    };

                    // A pick is on the layer it names, by its title, else its
                    // table, on the map its `mapId` names, whichever layer
                    // picks by then. One on a basemap names map tiles, which
                    // are rows of no table: its select holds their ids
                    // (autkMapState `tilesPickedOn`). One on any other layer
                    // the document does not list selects nothing (`pickOn`).
                    // A brush is the plot's its `plotId` names; one that
                    // names none is the first plot's. Either takes the place
                    // of what the node received, which no pick of a Map Editor
                    // node's tools after it leaves lit (`heard`).
                    const off1 = grammar.interactions.on('map:picking', ({ mapId, layerId, selection }) => {
                        takenRef.current = receivedNow();
                        const tiles = tilesPickedOn(grammar, spec, mapId, layerId, panes);
                        if (tiles) {
                            const view = { kind: 'map' as const, index: tiles.index };
                            receivedAtPickRef.current.set(selectionKeyOf(panes, view), new Set(receivedNow()));
                            personPicked(view);
                            sendOwnSelection({ [EDIT_SELECTION]: tilesTold(selection, tiles.zoom) }, view);
                            return;
                        }
                        const picked = pickOn(grammar, spec, mapId, layerId, panes);
                        if (picked) emitInteraction(selection, picked.table, { kind: 'map', index: picked.index, entry: picked.entry }, layerId);
                    });
                    const off2 = grammar.interactions.on('plot:selection', ({ plotId, selection }) => {
                        takenRef.current = receivedNow();
                        const brushed = plotId === undefined
                            ? (plotEntries(spec).length > 0 ? { index: 0, entry: plotEntries(spec)[0] } : null)
                            : plotEntryOf(spec, panes, plotId);
                        if (brushed) emitInteraction(selection, brushed.entry?.dataRef, { kind: 'plot', ...brushed });
                    });
                    interactionOffRef.current = [off1, off2];
                }

                // The map or plot drawn again shows none of the pick or brush
                // this node sent before: it says so, as a Vega chart does when
                // it compiles (hook/useVega.ts), so the views linked to it stop
                // showing that selection too. The map tiles that the tags on
                // the node hold come back selected (autkTileSelection
                // `tilesPutBack`), as a chart's point selection does, and it
                // says those too. A draw for a Map Editor node's edit keeps
                // every selection: the pick stays to edit again, and lights up
                // on the new map below.
                // One report tells each view's: the tiles put back, and every
                // other select that held a selection empty, under the key it
                // was sent under, marked as the draw's (DRAWN_AGAIN).
                // An agent's selection one held is told so marked, as no
                // person's: the draw puts it back below (settleAgentSelections).
                const keys = panes.map((pane) => selectionKeyOf(panes, pane));
                const after = preview ? null : selectsAfterDraw(
                    heldSelectsRef.current, putBack, keys, ({ index }) => selectionKeyOf(panes, { kind: 'map', index }),
                );
                if (after) {
                    // What the linked views sent before a pick counts again
                    // where this draw lost the pick.
                    for (const [key, select] of heldSelectsRef.current) {
                        if (holdsSelection(select) && !after.held.has(key)) receivedAtPickRef.current.delete(key);
                    }
                    if (after.held.size === 0) takenRef.current = NONE_RECEIVED;
                    heldSelectsRef.current = after.held;
                    if (after.emptied.length > 0 || after.held.size > 0) tell(after.told);
                    // More tiles than a select names light here: from then on
                    // it says how many they are, and not which.
                    for (const { map, numbers } of putBack.back) {
                        if (numbers.length > SELECTION_ID_CAP) grammarMaps(grammar)[map.index]?.setSelection?.(map.title, numbers);
                    }
                    // The new views show no agent's selection yet, nor the select
                    // one went back to: each entry goes back in them. A person's
                    // pick of rows that took its place is gone with the draw,
                    // and one of map tiles keeps it, as on a chart.
                    agentShownRef.current.clear();
                    agentBeforeRef.current.clear();
                    for (const key of [...agentDismissedRef.current.keys()]) {
                        const view = agentViewOf(key), entry = agentEntriesRef.current[key];
                        if (!view || !entry || !agentTilesIn(view, entry)) agentDismissedRef.current.delete(key);
                    }
                    agentRestoredRef.current.clear();
                    lostSelectsRef.current = after.emptied.filter(([key]) => keys.includes(key));
                }
                settleAgentRef.current(true);
                lostSelectsRef.current = [];
                // The tags that hold what came back stay as they are, and the
                // others are emptied (autkViewBehavior), in the same moment as
                // the flow is told, so no node reads a tag without its tiles.
                if (after && !drawing?.tagsTold) {
                    if (drawing) drawing.tagsTold = true;
                    onTagsKeptRef.current?.(tileReadsKept(tags, after.told), toldRef.current);
                }

                // A node that only draws its input hands on what it was fed, as
                // it came: the edits a Map Editor node feeding it made, as its
                // last run made them.
                if (onlyDrawsItsInput) {
                    handOnRun(data.input ?? null);
                    if (!preview && !signal?.aborted) handedInputRef.current = data.input ?? null;
                    handOnSelection();
                }
                // A selection still active from before this draw lights up
                // the new map too, as a Vega chart re-applies its own.
                const lit = lightHighlights();
                // Any other hands on what it loads and computes, as a compute
                // step does (autkHandOn): its input's tables when it reads
                // them, as it was fed them, not as a Map Editor node's preview
                // draws them; then its own; then each table its passes and its
                // sources after compute wrote, as its own run made them, so no
                // pass runs again. A draw for a preview hands nothing on.
                if (handsOnWhatItMakes) {
                    // A read-back that failed fails the run as a compute step's
                    // does, naming it, and hands nothing on: no part of its
                    // tables goes on under Done. The maps it drew stay.
                    if (readBackFailure !== null) {
                        const message = computeFailedMessage([readBackFailure]);
                        emit({ code: 'error', content: message });
                        showToast(message, 'error');
                        return;
                    }
                    const exports = (grammar as any)?.data;
                    const input = handsOnInput && data.input
                        ? autkSourcesFrom(await readInput(data.input), spec, { alias: false })
                        : null;
                    // The run drew the one layer an input brings under the input's name, as a table beside it. A drop of that
                    // name drops the layer, and a shade pass's rows are of the layer's type.
                    const ofItsLayers = (entry: any) => namedByItsLayers(entry, input?.names ?? new Map());
                    const tables = await handOnTables({
                        held: withRows(heldTables(inputTablesOf(input), ownLayers), '[autk-grammar] not handing on empty table(s): '),
                        passes: (Array.isArray(spec.compute) ? spec.compute : [])
                            .map((pass: any) => (passKind(pass) === 'shade' ? ofItsLayers(pass) : pass)),
                        after: afterPasses.map((source) => (source?.type === 'drop' ? ofItsLayers(source) : source)),
                        // autk-grammar's `data` lists each table a pass wrote
                        // under its key, as the pass's collection itself.
                        computed: async (name, workspace) => {
                            const key = autkTableKey(workspace, name);
                            if (!exports || typeof exports !== 'object' || !(key in exports)) return undefined;
                            const collection = await exports[key];
                            return collection ? { collection } : undefined;
                        },
                        readBack: (name, workspace) => readBacks.get(autkTableKey(workspace, name)),
                        crs: (collection, workspace) => workspaceCrs(
                            collection, workspace, crsOf, String((grammar as any)?.workspaceCrs ?? 'EPSG:3395'),
                        ),
                        // A table read back holds the input rows' marks too
                        // when a source after compute wrote into one the map
                        // drew from its input: none goes on.
                        heights: (table, rows, how) => (how === 'computed'
                            ? asHandedFromTheRun(table, rows, rows !== undefined && handedWithDefaults(rows, uses))
                            : asHandedFromTheRun(table, undefined, false)),
                    });
                    handOnRun(await handOnOutput(tables, {
                        jsInterpreter: data.jsInterpreter, nodeId, onDashboard: !!dashboardOn, stored: storedHandOnRef, ran,
                    }));
                }
                // A partial drop still drew something; say what it lost rather
                // than leaving the console as the only record. It rides as the
                // success output, since a render node's body is its map, with
                // each compute pass it left out, the rows a map has no shape to
                // draw of and why a map goes without its image.
                const unshaped = await rowsNoMapDraws(spec, (grammar as any)?.data);
                // A layer of marks that drew none, as one of a column left
                // empty, counts as none asked for.
                const unmarked = markRefsOf(spec).length - marks.length;
                const counted = {
                    ...renderCounts,
                    layersRequested: renderCounts.layersRequested! - unmarked,
                    layersDrawn: renderCounts.layersDrawn! - unmarked,
                };
                const note = [partialRenderNote(counted), ...mapsWithoutMarks(spec, marks), ...leftOut, ...unshaped, ...unread]
                    .filter(Boolean).join(' ');
                if (note) summary = note;
                if (!preview) unread.forEach(reportMapProblem);
                if (drawing?.sheet) await showRedrawn(grammar, drawing, lit);
            } else {
                grammarRef.current = null;
                specRef.current    = null;
                const passes: any[] = Array.isArray(spec.compute) ? spec.compute : [];
                if (specDataSources.length > 0 && passes.length === 0) {
                    // Data-only node: emit the data downstream.
                    // Backend-loaded data lives in DuckDB; pass the artifact
                    // reference downstream (matches main's AUTK_DB) so the next node
                    // loads it straight from the DB. The in-browser fallback holds
                    // bare layers, which a downstream Data Pool cannot read: it sat
                    // on "No data yet" under this node's green Done (#248). So the
                    // fallback hands over the same shape the compute-only branch
                    // below does.
                    const out = backendRef
                        ?? (backendLayers
                            ? (await toPoolOutput(backendLayers, data.jsInterpreter, data.nodeId)) ?? backendLayers
                            : null);
                    handOnRun(out);
                    // The backend path hands back an artifact ref, not the
                    // tables, so name what the spec asked autk-db to create,
                    // and each input table a join wrote its columns onto -
                    // a short load has already failed above, so these exist.
                    // Their rows are unknown there, so no emptiness is claimed;
                    // only layers in hand are counted.
                    const tables = backendLayers
                        ? backendLayers.map((l) => countedItem(
                            autkTableKey(l.workspace, l.name), loadedRows(l), l.type === RASTER_TABLE ? 'cells' : 'features',
                        ))
                        : sectionTablesHandedOn(specDataSources);
                    summary = describeAutkRun('Loaded', 'table', tables);
                    summaryListsItems = tables.length > 0;
                    runCounts = {
                        sourceRows: backendLayers
                            ? totalCount(backendLayers.map((l) => loadedRows(l)))
                            : undefined,
                    };
                } else {
                    // Compute step: its passes run over the layers it holds, those
                    // its input brings and those its own data section loaded, and
                    // it hands every one on, each pass's result where autk-grammar
                    // writes it (applyComputeBlocks), by the rule every Autark
                    // node hands on by (autkHandOn). A step with a data section
                    // reads its input only when it names a table neither that
                    // section nor a pass makes (`handsOnItsInput`). Skip the extra
                    // AutkDb round-trip: upstream layers (from backend, or the
                    // in-browser fallback) are already normalized and exploded, and
                    // re-loading them through DuckDB + the buildings clusterer can
                    // strip custom per-feature properties. Apply WGSL blocks
                    // directly so the outputs (feature.properties.compute.<col>)
                    // reach downstream untouched.
                    const read = data.input && handsOnInput ? await readInput(data.input) : null;
                    // A pass, and a source after compute, that names no workspace
                    // is of the one its tables came in (utils/autkInput
                    // `inItsTablesWorkspace`).
                    if (read) spec = inItsTablesWorkspace(spec, read);
                    const computeInput = read && autkSourcesFrom(read, spec, { alias: false, noRows: true });
                    const drawnUnread = drawnLayersUnread(spec, read?.frames ?? []);
                    if (computeInput?.emptyReason && computeInput.sources.length === 0) {
                        inputProblemRef.current = { reason: computeInput.emptyReason, detail: computeInput.detail };
                    }
                    // A pass, and a source after compute, names the one layer an input brings by the input's name too,
                    // `input_0`: it reads, or drops, that layer, of which the step makes no copy, and a drop of an
                    // input that brings several drops them all (utils/autkInput `withInputNames`).
                    const step = withInputNames(spec, computeInput?.names, computeInput?.brings);
                    // Each layer keeps the workspace it came in, which a pass
                    // names to read it and which it is handed on in, and a
                    // raster of the input, which no pass computes over, goes
                    // on as it came (autkHandOn `inputTablesOf`).
                    const upstream = inputTablesOf(computeInput);
                    // The layers its data section loaded, which a layer of the
                    // input of the same name and workspace gives way to, as on a map.
                    const own = specDataSources.length > 0
                        ? (await loadedLayers()).map((l) => ({
                            name: l.name, type: l.type ?? 'polygons', geojson: l.geojson,
                            ...(l.workspace ? { workspace: l.workspace } : {}),
                        }))
                        : [];
                    const layerKey = (l: { name: string; workspace?: string }) => autkTableKey(l.workspace, l.name);
                    let layers = heldTables(upstream, own).map((l) => ({ ...l, type: l.type ?? 'polygons' }));
                    // The rows at hand, counted before the empty-layer drop
                    // below hides them, and of those the ones its data section
                    // loaded; a raster's rows are its cells (loadedRows), as a
                    // node that only loads data counts them. No layer at all
                    // (nothing connected, or an input this node cannot read)
                    // is no claim, not zero.
                    const rowsIn = layers.length > 0
                        ? totalCount(layers.map((l) => loadedRows(l)))
                        : computeInput?.inputProblem ? 0 : undefined;
                    const sourceRows = specDataSources.length > 0
                        ? totalCount(own.map((l) => loadedRows(l)))
                        : undefined;
                    // Drop empty layers (autk-db throws on an empty
                    // FeatureCollection, and an empty layer would surface as a
                    // blank tab in the downstream Data Pool); the compute below
                    // then only runs on layers that have features. A raster of
                    // the input goes on as it came (autkHandOn `withRows`).
                    const held = new Set([
                        ...layers.map(layerKey),
                        ...writtenTables(step).map((t) => autkTableKey(t.workspace, t.name)),
                    ]);
                    layers = withRows(layers, '[autk-grammar] compute node dropping empty layer(s): ');
                    if (passes.length > 0) {
                        const computeFailures: string[] = [];
                        // The passes run over the layers that have features, as
                        // a map node's do (passesAtHand): one over a dropped
                        // layer does not run, and a render layer of one is left
                        // out of its pass. Each by key, in its workspace. One
                        // that sees from places and cannot is a failure.
                        let runs: any[] = [];
                        try {
                            runs = passesAtHand(step.compute, held, new Set(layers.map(layerKey)), {
                                leftOut, unusable: new Set(computeInput?.unusable), problem: computeInput?.inputProblem,
                            });
                        } catch (err) {
                            throw new Error(computeFailedMessage([describeError(err)]));
                        }
                        // Its sources after compute run once its passes have,
                        // on the database the passes kept their results in
                        // (autkComputeBlocks), their file URLs resolved for
                        // the browser.
                        layers = await applyComputeBlocks(
                            layers, runs, computeFailures, {
                                after: resolveDataSourceUrls({ data: sourcesAfterPasses(step) }, false).data,
                                workspaces: spec.workspaces,
                                signal,
                                leftOut,
                            },
                        );
                        if (computeFailures.length > 0) {
                            // Emitting here would hand downstream nodes the
                            // untouched input under a green "Done" badge.
                            const message = [computeFailedMessage(computeFailures), ...drawnUnread].join(' ');
                            emit({ code: 'error', content: message });
                            showToast(message, 'error');
                            return;
                        }
                    }
                    summary = describeAutkRun(
                        'Computed',
                        'layer',
                        layers.map((l) => countedItem(
                            autkTableKey(l.workspace, l.name), loadedRows(l), l.type === RASTER_TABLE ? 'cells' : 'rows',
                        )),
                    );
                    const told = [...leftOut, ...drawnUnread];
                    if (told.length > 0) summary += `. ${told.join(' ')}`;
                    summaryListsItems = layers.length > 0;
                    runCounts = {
                        rowsIn,
                        ...(sourceRows !== undefined ? { sourceRows } : {}),
                        drawn: totalCount(layers.map((l) => loadedRows(l))),
                        ...(computeInput?.inputProblem ? { inputProblem: computeInput.inputProblem } : {}),
                    };
                    // An empty result is not passed on: downstream would get
                    // nothing under this node's error. The verdict below says why.
                    if (!renderOutcome(runCounts).empty) {
                        handOnRun(await handOnOutput(layers, {
                            jsInterpreter: data.jsInterpreter, nodeId: data.nodeId, onDashboard: !!dashboardOn, ran,
                        }));
                    }
                }
            }
            // A drawing no longer wanted once it had read its database
            // (supersede) ends here, as one stopped before: the node's outcome
            // is the next drawing's, or none for a node that left the page.
            if (signal?.aborted) throw new RunCancelled();

            // dev/136: a data or compute run that produced only EMPTY tables
            // produced nothing. The counts ride as data, so the same rules
            // that judge a map decide who is at fault: a data node's own
            // sources loading nothing is `empty-source`, a compute node fed
            // nothing is `no-input-rows`.
            const outcome = runCounts ? renderOutcome(runCounts) : null;
            if (outcome?.empty) {
                showInputProblem(classifyAutkSpec(spec));
                const message = summary && summaryListsItems
                    ? `${outcome.message} ${summary.replace(/\.+$/, '')}.`
                    : outcome.message;
                emit({ code: 'error', content: message,
                       kind: emptyRenderKind(outcome.cause) } as any);
                showToast(message, 'error');
                return;
            }
            // A render node reports through its map/plot; a data or compute
            // node has only this line to show that it did something (#282).
            setRunSummary(summary);
            emit({ code: 'success', content: summary ?? '' });
        } catch (err: any) {
            // A drawing no longer wanted (supersede) says nothing, however it
            // ended; the next drawing replaces what it left. The maps it drew
            // go as it ends (drawGrammar), and its outcome is the next
            // drawing's, or none for a node that left the page. It does not
            // let go of the node's grammar and document as a failed run does
            // (below), so an edit a Map Editor node feeding it makes still
            // draws.
            if (drawing && (isRunCancelled(err) || drawing.cancel.signal.aborted)) {
                drawing.cancelled = true;
                return;
            }
            // A run that failed before it held its grammar leaves the node no
            // map to light or to read, as the failures above leave it: the last
            // run's maps were destroyed when this one began.
            if (!wired) {
                grammarRef.current = null;
                specRef.current = null;
            }
            const msg = withoutInputRow(describeError(err));
            logFailure(msg);
            emit({ code: 'error', content: msg });
            showToast(msg, 'error');
        }
    };

    /**
     * List a run among the node's runs in the provenance drawer, under its id, as every node
     * lists its runs (#448, #860) and as the Vega-Lite node files its draws
     * (hook/useVega): its times and its document as written. A failed run is
     * listed too, as a code node's is, with "error" as what it made.
     */
    const recordRun = (run: { startedAt: Date; code: string }, outcome: string) => {
        if (!recordsProvenance) return;
        const type = (data.input as any)?.dataType;
        const typesIn: string[] = type == null ? [] : Array.isArray(type) ? type : [type];
        nodeExecProv(
            formatDate(run.startedAt),
            formatDate(new Date()),
            workflowNameRef?.current ?? '',
            data.nodeId,
            mapTypes(typesIn),
            mapTypes(outcome === 'error' ? ['error'] : typesIn),
            run.code,
        );
    };

    /**
     * Run the spec, and always leave the "exec" state (#271).
     *
     * The runner (FlowProvider's Run All) has no promise to await: it waits
     * for this node's output to flip to success or error, and until then the
     * whole run - and every later Run / Run All click - is held. runGrammar
     * has several early returns and awaits a WebGPU probe, a dynamic import
     * and the library's own async init, any of which can throw or hang in
     * ways its inner try/catch never sees. So the terminal output is
     * guaranteed here, in a finally, rather than hoped for in the body.
     *
     * With *preview*, the map is drawn again for an edit a Map Editor node
     * feeding it made: a draw and nothing else. No run is filed, the node's
     * state stays as its last run left it, and nothing is handed on.
     *
     * A document that reaches the node while a drawing is under way waits
     * behind it, and ends it when it will draw in its place: when it is a
     * run's, or a redraw's behind a redraw, passes the checks a run makes
     * before it lets the node's last maps go (checkDocument), and is still
     * the one waiting once they have. That drawing is then no longer wanted:
     * the end of a database it holds, or that starts for it, begins at once
     * (supersede), it hands nothing on, gives the node no outcome, and the
     * maps it drew go as it ends. A document the checks refuse ends nothing:
     * it waits its turn, and its refusal shows once the drawing under way has
     * ended, beside that drawing's maps unless a document that passed the
     * checks waited before it and ended that drawing.
     *
     * A drawing a run reaches the node during (the map drawing new rows on
     * its own when its Play's browser part comes) gives the node no outcome
     * (setOutputFromOutside). The drawing the run's document starts once it
     * has ended, and its hand-on, or its outcome when it hands nothing on,
     * ends the run. A run that ends before its document reaches the node
     * (the widgets pass refuses it, or the run is stopped), or that does not
     * run the node, leaves the reason it shows there: the drawing under way
     * draws to its end, gives the node no outcome, and hands on what it drew
     * as rows that end no run (`endsNoRun`, runGrammar's `handOnRun`), so
     * neither ends the run or is reported to it.
     *
     * With *opensWith*, the map draws the stored result its dataflow opens
     * with (`Drawing.opensWith`): drawn or not, the node shows what it opened
     * with, its tags stay as they are, and no run is listed. Nor is one with
     * *onlyShown*: the map draws, by itself, an input that brings nothing new
     * here (NodeOutput).
     */
    const drawGrammar = async (
        specString: string, preview = false, opensWith?: string, onlyShown = false,
    ): Promise<void> => {
        // A node that has left the page starts no run: a draw asked for as
        // it left, or a run queued behind the one under way (see mountedRef).
        if (leftPage()) return;
        const text = typeof specString === 'string' ? specString : JSON.stringify(specString);
        if (runningRef.current) {
            // A run is under way (a redraw on new input, or a Play): run once
            // more when it ends, with the latest document, rather than two runs
            // racing for the same canvas. A run asked for wins over a redraw,
            // and keeps its document: a Map Editor node's redraw is of the
            // document the node last drew, older than the run's, and the run
            // draws the edits too.
            const queued = pendingSpecRef.current;
            const pending = preview && queued && !queued.preview
                ? queued
                : { spec: text, preview: preview && (queued?.preview ?? true), onlyShown };
            pendingSpecRef.current = pending;
            // What the node's tags keep is that run's own drawing's to tell.
            if (!preview) onTagsKeptRef.current?.(null);
            // The drawing under way is no longer wanted when a run's document
            // waits behind it, or a redraw's behind a redraw, that will draw
            // in its place: one that passes the checks the run makes before
            // it lets the node's last maps go (checkDocument), and is still
            // the one waiting once they have, this very entry, which a redraw
            // meeting a run's leaves in place (supersede). One they refuse,
            // or whose check throws, ends nothing.
            const underWay = drawingRef.current;
            if (underWay && (!pending.preview || underWay.preview)) {
                void checkDocument(pending.spec).then((checked) => {
                    if (!checked.refusal && !checked.failed && pendingSpecRef.current === pending) supersede(underWay);
                });
            }
            return;
        }
        lastSpecRef.current = text;
        hasRunRef.current = true;
        runningRef.current = true;
        inputProblemRef.current = null;
        let settled = false;
        let failed = false;
        // This drawing, as a run that reaches the node sees it.
        const drawing: Drawing = {
            trigger: triggerSeenRef.current, overtaken: false, preview, cancel: new AbortController(), cancelled: false,
            letLastGo: false, awaitsTiles: false, stopped: false, tagsTold: !!opensWith, opensWith, onlyShown, gone: [],
            sheet: null, shown: false,
        };
        drawingRef.current = drawing;
        if (opensWith) onTagsKeptRef.current?.(null);
        // The run as the provenance drawer lists it, once, as it ends (#860). A
        // dropped run is not listed, and neither is a redraw. The drawing a
        // run asked for once it overtook the drawing under way starts after
        // that one, and its run is listed from when it reached the node.
        const reached = preview ? null : runReachedRef.current;
        if (!preview) runReachedRef.current = null;
        const run = { startedAt: reached ?? new Date(), code: writtenRef.current, listed: false };
        const listRun = (outcome: string) => {
            if (run.listed || leftPage() || preview || opensWith || onlyShown || drawing.overtaken) return;
            run.listed = true;
            recordRun(run, outcome);
        };
        const emit = (o: { code: string; content: string; waits?: boolean; onlyShown?: boolean }) => {
            // A document that reaches the node while this drawing waits is one of the same.
            if (onlyShown && o.code === 'exec') o = { ...o, onlyShown };
            // A dropped run says nothing (see mountedRef), nor does a drawing
            // no longer wanted (supersede), whatever it had done by then.
            if (leftPage() || drawing.cancelled || drawing.cancel.signal.aborted) return;
            if (o.code === 'success' || o.code === 'error') settled = true;
            if (o.code === 'error') failed = true;
            if (preview) return;
            // Nor does a drawing a run reached the node during: the drawing
            // that run's document starts gives the node its outcome, and is
            // the one its runs list, and a run that ends without one (its
            // document refused or stopped before it reached the node, or a
            // run that does not run the node) shows why on the node, which an
            // outcome would replace.
            if (drawing.overtaken) return;
            if (opensWith && settled) {
                // One that did not draw says so in its body, as before a run.
                if (failed) hasRunRef.current = false;
                nodeState.setOutput({
                    code: 'success', content: restoredLine(opensWith),
                    runKey: (data as { executedCode?: string }).executedCode,
                });
                return;
            }
            if (o.code === 'error' && marksNodeErrored && !askedQuietly(data.nodeId)) markNodeErrored?.(data.nodeId);
            nodeState.setOutput(settled && drawing.gone.length > 0 ? { ...o, gone: drawing.gone } : o);
            if (settled) listRun(o.code);
        };
        // The net itself lives in autkRunSettlement so it can be tested; see the
        // note there for why it is unreachable through this hook.
        try {
            await runAndAlwaysSettle(() => runGrammar(specString, emit, preview, drawing), {
                settled: () => settled,
                onError: (msg) => {
                    logFailure(msg);
                    emit({ code: 'error', content: msg });
                    showToast(msg, 'error');
                },
                onUnreported: () => {
                    emit({ code: 'error', content: UNREPORTED_MESSAGE });
                },
            });
            // A drawing a newer run of the node replaced says nothing, and is
            // listed, whatever it had done by then, with what it read, and
            // that as what it returned (recordRun). What it let go of the
            // node's last drawing as it started, it lets go of its own as it
            // ends, however it ended: the maps it drew, if any, and what the
            // node's body shows, so no map of a drawing no longer wanted
            // stays, whatever is drawn next. One a stop ended as it waited for
            // its map tiles is listed as a run that failed is. A redraw that
            // the page does not show yet ends in its own way (`endRedraw`).
            const dropped = drawing.cancelled || drawing.cancel.signal.aborted;
            if (dropped) listRun(drawing.stopped ? 'error' : 'replaced');
            if (drawing.sheet) {
                if (!drawing.shown && !leftPage()) endRedraw(drawing.sheet, dropped);
            } else if (dropped && drawing.letLastGo && !leftPage()) letLastDrawingGo(keepsView || editFedRef.current);
            // A drawing that told nothing of the node's tags as it drew tells
            // it now, but one a newer run replaced, whose own drawing does.
            // When it failed, or a stop ended it, the tags that hold map tiles
            // stay, for the next draw to put back: a document it refuses, or a
            // browser without WebGPU, takes nobody's tiles. Maps drawn before
            // it that it left on the page show what the node told last.
            const replaced = !drawing.stopped && (drawing.cancelled || drawing.cancel.signal.aborted);
            if (!preview && !drawing.tagsTold && !replaced && !leftPage()) {
                const tags = failed || drawing.stopped ? tagsOnView(flowNodesRef.current ?? [], data.nodeId) : [];
                onTagsKeptRef.current?.(tileReadsHeld(tags), drawing.letLastGo ? undefined : toldRef.current);
            }
        } finally {
            runningRef.current = false;
            if (drawingRef.current === drawing) drawingRef.current = null;
        }
        const next = pendingSpecRef.current;
        pendingSpecRef.current = null;
        if (next != null) await drawGrammarRef.current(next.spec, next.preview, undefined, next.onlyShown);
        // No redraw is left to take the place of a drawing still held.
        if (!runningRef.current) letHeldDrawingGo();
    };
    const applyGrammar = (specString: string): Promise<void> =>
        drawGrammar(specString, false, nodeState.output?.opensWith, nodeState.output?.onlyShown);
    // The run queued behind the one under way goes through the latest render's
    // drawGrammar, so it reads the node's input as it is when it starts, not
    // as it was when the run under way began.
    const drawGrammarRef = useRef(drawGrammar);
    drawGrammarRef.current = drawGrammar;

    // An edit made in a Map Editor node feeding this map, or an edit's code
    // put back: the map, once drawn, draws again once the edits stop coming,
    // keeping its view and what was set on its layers. A redraw only: no run.
    const editVersion = feedsVersion(feeds);
    const editVersionRef = useRef(editVersion);
    useEffect(() => {
        if (editVersionRef.current === editVersion) return;
        editVersionRef.current = editVersion;
        if (!hasRunRef.current || lastSpecRef.current == null || grammarRef.current == null) return;
        const timer = setTimeout(() => {
            savedLayersRef.current = snapshotMapLayers(grammarRef.current, editIndexOf(panesRef.current));
            if (lastSpecRef.current != null) void drawGrammarRef.current(lastSpecRef.current, true);
        }, 120);
        return () => clearTimeout(timer);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editVersion]);
    useEffect(() => () => {
        if (editFedRef.current) registerEditMap(data.nodeId, null);
    }, [data.nodeId]);
    // The Map Editor node's interaction edge moved to another view of the
    // node, once it is drawn: the node edits the map the edge names now.
    useEffect(() => {
        if (!editFedRef.current || !grammarRef.current) return;
        registerEditedMap(grammarRef.current, specRef.current, panesRef.current);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editView]);

    // As the Map Editor node feeding the map asks: Show only this layer hides
    // the map's other layers, and the layer an action works on, or the one
    // shown alone, is the one a click selects on. Each layer is back as it was
    // when the node stops asking. What the others light stays lit meanwhile
    // (autkMapState `showForEdits`), and what the layer an action leaves had
    // lit goes with the action's picks, so the views light it again where a
    // selection still names its rows.
    useEffect(() => {
        if (!editFed) return;
        const apply = () => {
            const session = mapSession(data.nodeId);
            const solo = session?.solo ?? null;
            const picking = session?.active?.table ?? solo;
            const current = soloRef.current;
            if ((current?.solo ?? null) === solo && (current?.picking ?? null) === picking) return;
            // On the map the node edits.
            const index = editIndexOf(panesRef.current);
            const before = current?.before
                ?? (solo !== null || picking !== null ? snapshotBeforeSolo(grammarRef.current, index) : null);
            soloRef.current = solo !== null || picking !== null ? { solo, picking, before } : null;
            const cleared = showAsEditsAsk(grammarMaps(grammarRef.current)[index], { map: mapEntries(specRef.current)[index] }, current, before);
            if (cleared && current?.picking) {
                litRef.current.lit.delete(litKey({ kind: 'map', index, table: current.picking, positions: [] }));
                syncHighlightsNow();
            } else lightTiles();
        };
        apply();
        return onMapSession(data.nodeId, apply);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [data.nodeId, editFed]);

    /** Re-probe WebGPU and, if it is there now, run the last spec (#272). */
    const checkGpuAgain = async () => {
        setGpuChecking(true);
        try {
            const support = await reprobeWebGpuSupport();
            if (support.supported) {
                setGpuBlocked(null);
                if (lastSpecRef.current != null) await applyGrammar(lastSpecRef.current);
            } else {
                const message = support.reason ?? 'Autark nodes need WebGPU, which this browser does not provide.';
                setGpuBlocked(message);
                showGpuToast(message);
            }
        } finally {
            setGpuChecking(false);
        }
    };

    // Curio → grammar: which rows to highlight, from two places. A Data Pool
    // marks each feature interacted:'1'/'0' and re-emits its rows, so the input
    // carries the flags. A chart joined to this one by a direct interaction edge
    // sends its selection as `data.interactions`, matched against this node's
    // own rows the way the pool matches (utils/selectionMatch). A row is
    // highlighted when either says so; nothing is redrawn for it.
    //
    // Per layer: a multi-layer wrapper carries flags on the layer the brush was
    // for, and an Autark pick names its layer, so a roads-only brush lights up
    // roads alone. A selection that names no layer (a Vega chart's) lands on the
    // table the node's one view says, or all of several say alike, else on the
    // input's first (autkViews `unnamedLandsOn`). The newest selection takes the place of the
    // one before it, but a Map Editor node's own pick only on the layer picked
    // on: what a chart lit on another stays (`heard`).
    //
    // Per view: a selection delivered on the node's own dot reaches every view,
    // each lighting the rows it draws of the table the selection lands on. One
    // delivered on a view's dot (`toView`, providers/flow/interactionRoutes)
    // reaches that view alone, on the table it names when the view draws it,
    // else on the view's own: a map's picking layer, a plot's table. The view
    // then acts as if the selection were made in it: the grammar's call for it
    // carries it on to the views the node's `links` join it to. So the grammar
    // is asked only for the views whose rows changed, every clear before any
    // light (autkViews `lightViews`).
    //
    // The map tiles a map shows selected are no rows: they light first, on a
    // node with no input too (`lightTiles`). Nothing lights on a drawing held
    // while its node draws again, whose rows are no longer the input's: the
    // redraw lights its own.
    const syncHighlights = async () => {
        lightTiles();
        const grammar = grammarDrawn();
        const spec    = specRef.current;
        const current = dataRef.current;
        const { newest, before } = heard();
        if (!grammar || !spec || !current.input) return;
        // A later sync lights instead of this one: it reads newer selections.
        const turn = ++syncTurnRef.current;

        // The layers as the map drew them, a Map Editor node's edits made. A
        // map drawn again meanwhile lights them itself.
        const layers = drawnSourcesFrom(await readDrawnInput(current.input), spec).sources;
        if (layers.length === 0 || grammarDrawn() !== grammar) return;

        // Each selection by the key of the table it lands on: what came before
        // a Map Editor node's pick, on none that such picks were on.
        const { whole, byView } = receivedByView([...newest, ...before], panesRef.current);
        const landing = (sent: readonly Received[], where: (named: string | undefined) => string | undefined) => {
            const lands = new Map<string, IncomingSelection[]>();
            for (const { layer: named, selection } of byAutkLayer(sent)) {
                const key = where(named);
                const pickedOn = layers.some((l) => tableKeyOf(l) === key && selection.exceptOn?.includes(l.outputTableName));
                if (key !== undefined && !pickedOn) lands.set(key, [...(lands.get(key) ?? []), selection]);
            }
            return lands;
        };
        // Each layer by key (tableKeyOf): a selection that names its layer
        // lands on the first layer of that name, and an Autark node of
        // several views sends a select per view, each on its own layer
        // (utils/autkSelects). One that names none of them, as a chart's names
        // none, lands where the node's views have it (autkViews
        // `unnamedLandsOn`), or on none.
        const unnamed = unnamedLandsOn(spec, layers.map(tableKeyOf), (key) => writtenFromRef.current[key] ?? key);
        const direct = landing(whole, (named) => {
            const layer = layers.find((l) => l.outputTableName === named);
            return layer ? tableKeyOf(layer) : unnamed;
        });
        // The rows a view receives alone, by the key of the table they land
        // on, matched against the input table that holds that table's rows.
        const featuresOf = (key: string) =>
            layers.find((l) => tableKeyOf(l) === (writtenFromRef.current[key] ?? key))?.geojsonObject;
        const receivedRows = (pane: string, tables: Array<{ name: string; key: string }>, own: string | undefined) => {
            const lands = landing(byView.get(pane) ?? [], (named) => tables.find((table) => table.name === named)?.key ?? own);
            const rows = new Map<string, number[]>();
            for (const [key, selections] of lands) {
                const fc = featuresOf(key);
                if (fc) rows.set(key, matchSelections(selections, featureRows(fc)));
            }
            return rows;
        };
        const joined = (a: readonly number[] | undefined, b: readonly number[] | undefined) =>
            [...new Set([...(a ?? []), ...(b ?? [])])];

        // Input rows per layer; each target turns them into its own positions.
        const rowsByLayer = new Map<string, number[]>();
        for (const layer of layers) {
            const fc = layer.geojsonObject;
            const key = tableKeyOf(layer);
            const flagged = ((fc.features ?? []) as any[]).reduce<number[]>((acc, f, i) => {
                if (f.properties?.interacted === '1') acc.push(i);
                return acc;
            }, []);
            const selected = direct.has(key) ? matchSelections(direct.get(key)!, featureRows(fc)) : [];
            rowsByLayer.set(key, [...new Set([...flagged, ...selected])]);
        }
        // A table a pass wrote lights the rows of the table it holds the rows
        // of, both by key.
        for (const [key, root] of Object.entries(writtenFromRef.current)) {
            rowsByLayer.set(key, rowsByLayer.get(root) ?? []);
        }
        // A map layer names the rows it lights by the positions its map drew
        // them at, read back once a draw (`drawnRowsOf`), in its map's
        // workspace, and lights them on its own map alone, so two maps of one
        // table light only their own rows: the rows every view gets, and those
        // its map receives alone.
        const mapRefs = mapLayerRefs(spec).map(({ index, entry, ref }) => ({
            index, ref, workspace: autkWorkspaceOf(entry), key: autkTableKey(autkWorkspaceOf(entry), ref.dataRef),
        }));
        const mapReceived = mapEntries(spec).map((entry, index) => {
            const workspace = autkWorkspaceOf(entry);
            const own = pickLayerOf(entry);
            return receivedRows(
                `map:${index}`,
                mapRefs.filter((ref) => ref.index === index).map(({ ref, key }) => ({ name: ref.dataRef, key })),
                own === undefined ? undefined : autkTableKey(workspace, own),
            );
        });
        // And the rows of an agent's selection a view shows, or of the select
        // it went back to, on that view alone.
        const agentLit = agentLitRows(layers);
        const mapRows = mapRefs.map(({ index, key }) =>
            joined(joined(rowsByLayer.get(key), mapReceived[index]?.get(key)), agentLit.get(`map:${index}`)?.get(key)));
        const drawnOrders = await Promise.all(mapRefs.map(({ index, ref, workspace }, at) =>
            (mapRows[at].length > 0 ? drawnRowsOf(grammar, workspace, ref.dataRef, index) : null)));
        if (grammarDrawn() !== grammar) return;
        const views: LitView[] = mapRefs.map(({ index, ref, key }, at) => {
            const positions = tablePositions(mapRows[at], drawnOrders[at] ?? loadOrdersRef.current[key]?.map);
            // With nothing coming in, from the node's input or along an edge
            // to this view, a layer keeps the features its document picks
            // (`pickedComps`), which the grammar's run lit as it drew it, as
            // a plot keeps its `selection` below: they are already positions
            // among the features the layer draws.
            const orPicked = (lit: number[], layer: any): number[] =>
                (lit.length > 0 || !Array.isArray(layer.pickedComps) ? lit : layer.pickedComps.filter(Number.isInteger));
            // A table drawn as marks lights, in each layer of them, the marks
            // of those rows: a row can have several, or none.
            const marks = marksDrawnOf(grammar, index, key)
                .map(({ id, ref: layer, rows }) => ({ id, positions: orPicked(tablePositions(mapRows[at], rows), layer) }));
            const named = marks.length > 0 ? highlightedLayerOf(grammar, ref.dataRef, index) : undefined;
            return {
                kind: 'map' as const, index, table: ref.dataRef,
                positions: marks.find(({ id }) => id === named)?.positions ?? orPicked(positions, ref),
                ...(marks.length > 0 ? { marks } : {}),
            };
        });
        for (const [index, plotSpec] of plotEntries(spec).entries()) {
            // A plot of a table a pass wrote holds the rows the pass kept.
            const plotTable = autkTableKey(autkWorkspaceOf(plotSpec), plotSpec.dataRef);
            const rows = joined(
                joined(
                    rowsByLayer.get(plotTable),
                    receivedRows(`plot:${index}`, [{ name: plotSpec.dataRef, key: plotTable }], plotTable).get(plotTable),
                ),
                agentLit.get(`plot:${index}`)?.get(plotTable),
            );
            const written = writtenRowsOf(grammar, plotSpec.dataRef, autkWorkspaceOf(plotSpec));
            const kept = written ? await written : null;
            if (grammarDrawn() !== grammar) return;
            const sel = tablePositions(rows, kept ?? loadOrdersRef.current[plotTable]?.load);
            // With nothing coming in, from the node's input or along an edge
            // to this view, a plot keeps the selection its document writes
            // (`selection`), which the grammar's run applied as it drew it:
            // the plot selects those rows again, and the layers it is linked
            // to light them, as a selection set in the plot does. Its
            // `selection` is already positions among the rows the plot draws.
            const own: number[] = Array.isArray(plotSpec.selection) ? plotSpec.selection : [];
            views.push({
                kind: 'plot',
                // The grammar knows a plot by its id, else by its table (plotKey).
                plot: plotKey(panesRef.current, index) ?? plotSpec.dataRef,
                positions: sel.length > 0 ? sel : own,
            });
        }
        if (syncTurnRef.current !== turn) return;
        // What this grammar's views light, kept for the next sync; a draw makes
        // a new grammar, whose views light nothing yet.
        if (litRef.current.grammar !== grammar) litRef.current = { grammar, lit: new Map() };
        lightViews(grammar, views, litRef.current.lit);
    };
    const lightHighlights = (): Promise<void> => syncHighlights().catch((err) => {
        // Same reason as GrammarEditor's: an escaped rejection here
        // surfaces as the dev-server overlay rather than as a node error.
        console.error("[autk-grammar] interaction sync failed:", err);
    });
    const syncHighlightsNow = () => { void lightHighlights(); };
    // A selection this node made, back through a Data Pool, is what it already
    // shows. A plot's brush IS its selection, so putting it back replaces the
    // brush, and an empty one (a press between two bars) erases the brush the
    // pointer is still drawing. A redraw and a direct selection still apply it.
    const syncedInputRef = useRef<unknown>(undefined);
    useEffect(() => {
        const previous = syncedInputRef.current;
        syncedInputRef.current = data.input;
        if (echoedCircles(data.input, previous).length === 0) handedInputRef.current = null;
        handOnSelection();
        if (selectionEchoSource(data.input, previous) === data.nodeId) return;
        syncHighlightsNow();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [data.input]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
    useEffect(syncHighlightsNow, [(data as any).interactions]);

    // What this node's map draws and lights, as autk-map and autk-db hold it,
    // for the e2e tests: nothing from the start of a draw until the page shows it.
    useEffect(() => {
        // The map *view* names, else the first: its index among the maps the
        // last draw made, its entry, and its layers, each a table of the
        // map's workspace.
        const mapOf = (view: string | number | undefined) => {
            const index = view === undefined ? 0 : mapIndexOf(panesRef.current, view);
            const entry = index < 0 ? undefined : mapEntries(specRef.current)[index];
            const workspace = autkWorkspaceOf(entry);
            const drawn: DrawnTables = {
                features: (table) => drawnFeaturesOf(grammarShown(), workspace, table),
                rows: (table) => drawnRowsOf(grammarShown(), workspace, table, view === undefined ? undefined : index),
            };
            return { index, entry, drawn };
        };
        mapStateReaders.set(data.nodeId, {
            state: (view) => {
                const { index, entry, drawn } = mapOf(view);
                if (index < 0) return Promise.resolve(null);
                return view === undefined
                    ? mapStateOf(grammarShown(), specRef.current, drawn)
                    : mapStateOf(grammarShown(), { map: entry }, drawn, index);
            },
            featureAt: async (table, position, view) => {
                const { index, drawn } = mapOf(view);
                if (index < 0) return null;
                return drawnFeatureAt(grammarShown(), table, await drawn.features(table), position,
                    view === undefined ? undefined : index);
            },
            views: () => mapViews(grammarShown()),
            showFramed: () => showFramedViews(grammarShown()),
            drawing: (view) => {
                const { index } = mapOf(view);
                return index < 0 ? null : mapDrawingOf(grammarShown(), index);
            },
            // The tour the map plays, or last played: the grammar keeps the
            // last one played on each map of its run (its `tours`).
            tourEnded: async (view) => {
                const { index } = mapOf(view);
                const tour = index < 0 ? undefined : (grammarShown() as any)?.tours?.[index];
                if (!tour?.done) return false;
                await tour.done;
                return true;
            },
            handed: (table, view) => {
                const { index } = mapOf(view);
                if (index < 0) return Promise.resolve(null);
                return Promise.resolve(handedFeaturesOf(grammarShown(), table, index));
            },
        });
        return () => {
            mapStateReaders.delete(data.nodeId);
            turnBack.delete(data.nodeId);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [data.nodeId]);

    // #662: a selection tag on this node reads the features of the layer its
    // pick or brush came from, the rows a direct selection is matched against
    // above (utils/references/viewSelections). A pick names their positions,
    // or their key values when the view names selectFields.
    useEffect(
        () =>
            provideViewRows(data.nodeId, async (layer) => {
                const spec = specRef.current;
                const input = dataRef.current.input;
                if (!spec || !input) return null;
                const sources = drawnSourcesFrom(await readDrawnInput(input), spec).sources;
                // A view's tables are of its workspace: that of the views
                // that draw the layer, else of the first view.
                const layerName = layer ?? selectionLayerOf(spec);
                const workspace = workspaceOfLayer(spec, layerName);
                const named = rowsTableOf(layerName, workspace);
                const source = sources.find((s) => named !== undefined && tableKeyOf(s) === autkTableKey(workspace, named))
                    ?? sources[0];
                if (!source) return null;
                const fc = source.geojsonObject as { features?: any[] };
                const first = (fc.features ?? []).find((f) => f?.properties);
                return { rows: featureRows(fc), columns: Object.keys(first?.properties ?? {}) };
            }),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [data.nodeId],
    );

    // An agent's view.picture sees one of this node's maps or plots as this
    // tab shows it (utils/viewPictures): the view *view* names by its id (a
    // plot by its key too), else the first map, else the first plot, among
    // the views the last draw made (autkViews `mapIndexOf`). A map is seen
    // once the tiles in its view have come (autkMapTiles `tilesSettled`), and
    // a plot is drawn from the SVG autk-plot drew in its element
    // (autkMapDrawing `plotPicture`).
    useEffect(
        () =>
            providePicture(data.nodeId, async (view) => {
                const grammar = grammarShown();
                const panes = panesRef.current;
                if (!grammar || !panes) return { declined: 'not-drawn' };
                const index = view === null
                    ? (panes.some((pane) => pane.kind === 'map') ? 0 : -1)
                    : mapIndexOf(panes, view);
                if (index >= 0) {
                    const map = grammarMaps(grammar)[index];
                    await tilesSettled(map);
                    return mapPicture(map);
                }
                const plot = panes.find((pane) => pane.kind === 'plot' && (view === null || pane.id === view || pane.key === view));
                if (!plot) return { declined: 'no-view' };
                return plotPicture(document.getElementById(viewElementId(data.nodeId, 'plot', plot.index)));
            }),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [data.nodeId],
    );

    // A starter document chosen from the arriving input, the way every grammar
    // node fills an empty editor (hook/useStarterSpec): once, only into an
    // empty editor, only after an input has arrived, never over a document
    // written in from outside nor for a node that opens with its package's
    // starter. A bundle is read the way the run reads it, so it downloads
    // once; a single frame needs only its preview.
    const { starter: starterSpec, choosing: choosingStarter } = useStarterSpec({
        input: data.input,
        buffer: nodeState.code,
        written: data.defaultCode,
        enabled: !opensWithPackageStarter(data.nodeType),
        read: (input) => {
            const type = (input as any)?.dataType;
            return type === 'list' || type === 'dict' || type === 'outputs'
                ? readInput(input)
                : readAutkInput(input, { preview: true });
        },
        choose: autkStarterText,
    });

    // The states before anything is drawn: nothing connected, an upstream that
    // has not run or failed, an input this node cannot read, an empty editor, a
    // document not run yet. Written into the container the map draws into, the
    // way the Vega-Lite node writes into its own (utils/writeEmptyState), so no
    // React state changes while someone types. A document that draws only what
    // it loads itself has nothing to say about an input. The editor counts as
    // holding the starter once one is chosen, as the Vega-Lite node counts it.
    const liveCode = isEmptySpecBuffer(nodeState.code) && starterSpec !== undefined
        ? starterSpec
        : nodeState.code;
    const liveKind = classifyAutkSpecString(liveCode);
    const hasSpec = !isEmptySpecBuffer(liveCode);
    const needsInput = (() => {
        if (!hasSpec) return true;
        try {
            // A chip standing on its own holds its place (utils/autkSpecKind).
            return autkReadsInput(JSON.parse(withChipPlaceholders(liveCode)));
        } catch {
            return true;
        }
    })();
    const hasInput = data.input != null && data.input !== '';
    useEffect(() => {
        if (runningRef.current || gpuBlocked) return;
        // A map, a plot or a run summary is what the body shows then.
        if (grammarRef.current != null || runSummary) {
            noticeRef.current = null;
            return;
        }
        const problem = inputProblemRef.current;
        const reason = resolveGrammarEmptyReason({
            connected,
            upstreamErrored,
            upstreamRunning,
            upstreamStopped,
            onDashboard: !!dashboardOn,
            hasInput,
            hasSpec,
            needsInput,
            hasRun: hasRunRef.current,
            inputProblem: problem?.reason ?? null,
            drawsNothing: liveKind === 'compute',
        });
        const detail = reason === 'upstream-stopped' ? upstreamStopped ?? undefined : problem?.detail;
        // On a dashboard, while a step above the map downloads what it reads
        // on its first use, "Computing..." says how far on a line under it.
        const progress = reason === 'upstream-running' ? upstreamDownloads : undefined;
        noticeRef.current = reason == null
            ? null
            : { reason, words: { ...emptyStateWords(reason, liveKind, detail), progress } };
        writeNotice();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [connected, upstreamErrored, upstreamRunning, upstreamStopped, downloadsSaid, dashboardOn, hasInput, hasSpec, needsInput, liveKind, gpuBlocked, nodeState.output?.code, runSummary]);

    // Forward parent container resizes to AutkMap via a synthetic window.resize.
    // AutkMap binds only to window.resize (and exposes no per-instance resize API),
    // so node-handle drags are otherwise silent, but that dispatch is expensive and
    // fragile: each one makes *every* AutkMap on the page rebuild its WebGPU textures
    // and reconfigure its swapchain. Doing that every frame during a drag stalls the
    // canvas, and reconfiguring mid-render races AutkMap's render loop (its
    // getCurrentTexture() ends up invalidated), which its render-error latch then
    // swallows, leaving the map blank/white.
    //
    // So: keep the *cheap* CSS sizing on every tick (the width/height:100% canvas
    // stretches to fill the node during the drag), but fire the *expensive*
    // window.resize only once the size has settled, and on a macrotask (setTimeout)
    // rather than rAF, outside AutkMap's render window, so the GPU rebuild happens
    // exactly once, cleanly, and the canvas snaps crisp.
    useEffect(() => {
        const wrapper = wrapperRef.current;
        const target = wrapper?.parentElement;
        if (!wrapper || !target || typeof ResizeObserver === 'undefined') return;

        let lastW = -1, lastH = -1;
        let timer: ReturnType<typeof setTimeout> | null = null;

        const commit = () => {
            timer = null;
            const w = target.clientWidth, h = target.clientHeight;
            if (w <= 0 || h <= 0) return;
            // No-op guard: a same-size commit would still rebuild every map's GPU
            // textures, so drop it, unless a map of the node's draws at another
            // size than its canvas: one made, or sized by another node's resize,
            // while this node was at a size it has left since (sizedOffCanvas).
            // A commit while a run loads sees only the last run's maps; the run
            // sizes its own as it ends (sizeMapsToCanvas).
            if (w === lastW && h === lastH && !grammarMaps(grammarRef.current).some(sizedOffCanvas)) return;
            lastW = w; lastH = h;
            window.dispatchEvent(new Event('resize'));
        };

        const onResize = () => {
            // Cheap: track the parent every tick so the 100% canvas fills the node.
            const w = target.clientWidth, h = target.clientHeight;
            if (w > 0 && h > 0) { wrapper.style.width = w + 'px'; wrapper.style.height = h + 'px'; }
            // Hidden (a collapsed scenario's member, #662): shown again, even at
            // the size it had, the map gets its one GPU resize.
            else { lastW = -1; lastH = -1; }
            // Expensive: debounce the GPU rebuild until the drag settles.
            if (timer) clearTimeout(timer);
            timer = setTimeout(commit, 150);
        };

        // Mount: size immediately and do one initial GPU resize.
        const w0 = target.clientWidth, h0 = target.clientHeight;
        if (w0 > 0 && h0 > 0) { wrapper.style.width = w0 + 'px'; wrapper.style.height = h0 + 'px'; }
        commit();

        const ro = new ResizeObserver(onResize);
        ro.observe(target);
        return () => { ro.disconnect(); if (timer) clearTimeout(timer); };
    }, []);

    // On the page from the commit that mounts the node to the one that takes
    // it off, which removes its canvas too (see mountedRef). A passive
    // effect's cleanup runs later, and a run may go on in between. A drawing
    // under way as the node leaves is no longer wanted (supersede).
    useLayoutEffect(() => {
        mountedRef.current = true;
        return () => {
            mountedRef.current = false;
            supersede(drawingRef.current);
        };
    }, []);

    // Unsubscribe grammar event listeners and remove the map canvas's window
    // pointer listeners when the node is removed from the canvas (a deleted
    // node, a closed dataflow), and destroy its maps.
    useEffect(() => {
        return () => {
            interactionOffRef.current.forEach(f => f());
            pickFixCleanupRef.current?.();
            destroyLastMaps();
            letHeldDrawingGo();
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // Stable JSX reference across incidental re-renders, but identity changes
    // on run completion so NodeEditor switches to the output tab automatically.
    const contentComponent = React.useMemo<React.ReactNode>(
        () =>
            gpuBlocked ? (
                // Styled after providers/BackendHealthBanner: an explanation the
                // user can act on, in the node, rather than an empty box. The red
                // "Error" chip on the node header comes for free from the output
                // code set alongside this.
                <div
                    role="alert"
                    className="nodrag nopan nowheel"
                    style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 8,
                        padding: '14px 16px',
                        margin: 8,
                        border: '1px solid var(--curio-danger, #c0392b)',
                        borderRadius: 'var(--curio-radius-md, 6px)',
                        background: 'var(--curio-danger-bg, rgba(192, 57, 43, 0.08))',
                        color: 'var(--curio-danger-strong, #922b21)',
                        fontSize: 'var(--curio-font-size-md, 13px)',
                        lineHeight: 1.45,
                        overflow: 'auto',
                    }}
                >
                    <strong>WebGPU is not available</strong>
                    <span>{gpuBlocked}</span>
                    <button
                        type="button"
                        className="nodrag nopan"
                        aria-label="Check WebGPU again"
                        disabled={gpuChecking}
                        onClick={() => { void checkGpuAgain(); }}
                        style={{
                            alignSelf: 'flex-start',
                            padding: '4px 10px',
                            border: '1px solid currentColor',
                            borderRadius: 'var(--curio-radius-sm, 4px)',
                            background: 'transparent',
                            color: 'inherit',
                            cursor: gpuChecking ? 'progress' : 'pointer',
                        }}
                    >
                        {gpuChecking ? 'Checking…' : 'Check again'}
                    </button>
                </div>
            ) : (
                // The wrapper is always mounted - applyGrammar owns its
                // children (canvas / plot div) and empties it on every run - so
                // the data/compute feedback is a SIBLING React owns, not a child
                // the next run would wipe (#282). A map or plot fills the node
                // body, as a Vega-Lite chart does (#534): with a floor, the
                // drawing ran on under the node's footer. A data/compute node
                // has nothing to draw there, so the summary is the body.
                <div
                    ref={bodyRef}
                    className="nodrag nopan nowheel"
                    style={{ display: 'flex', flexDirection: 'column', width: '100%', height: '100%' }}
                >
                    {specKind === 'data' || specKind === 'compute' ? (
                        runSummary ? (
                            <div
                                data-curio-autk-summary={specKind}
                                style={{
                                    padding: '10px 14px',
                                    fontSize: 'var(--curio-font-size-md, 13px)',
                                    lineHeight: 1.5,
                                    color: 'var(--curio-text-primary, #1E1F23)',
                                    whiteSpace: 'pre-wrap',
                                    overflow: 'auto',
                                    // Same reason as Simple View's text pane
                                    // (#267): the wrapper's `nodrag` frees the
                                    // gesture, but the inherited
                                    // `user-select: none` still has to be
                                    // undone where the text actually is.
                                    userSelect: 'text',
                                    cursor: 'text',
                                }}
                            >
                                {runSummary}
                            </div>
                        ) : null
                    ) : null}
                    <div
                        ref={attachWrapper}
                        style={{
                            position: 'relative',
                            width: '100%',
                            flex: 1,
                            minHeight: 0,
                            overflow: 'hidden',
                        }}
                    />
                    {/* What a Map Editor node feeding the map does on it (#662): it
                        renders nothing, so nothing lies over the map. */}
                    {editFed ? <MapEditPointer mapId={data.nodeId} body={bodyRef} pane={editPane} sendSelection={sendEditSelection} /> : null}
                </div>
            ),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [nodeState.output, gpuBlocked, gpuChecking, runSummary, specKind, editFed, editPane],
    );

    return {
        applyGrammar,
        contentComponent,
        // The rows of panes its views are arranged in, which a notebook cell
        // gives a map's height each.
        viewRows,
        drawsAlone: !needsInput && autkOnlyDrawsItsInputString(liveCode),
        // A dot per view with an id, of a node of several views.
        ...(dynamicHandles ? { dynamicHandles } : {}),
        // Only ever offered for an empty editor, so it cannot displace real
        // work, and it steps aside for a document written in from outside.
        defaultValueOverride: starterSpec,
        // And it is a starter, not the map's document, until someone edits it.
        ...(starterSpec !== undefined ? { defaultValueIsStarter: true } : {}),
        ...(choosingStarter ? { choosingStarter: true } : {}),
        setOutputCallbackOverride: setOutputFromOutside,
    };
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

// The spec classifier moved to ``utils/autkSpecKind`` so the dashboard's layout
// pass can ask what kind of step a node is without importing this module and
// with it the WebGPU renderer. Re-exported here because every existing caller,
// including the behaviour tests, imports it from this file.
export type { AutkSpecKind } from '../../utils/autkSpecKind';
export { classifyAutkSpec, classifyAutkSpecString } from '../../utils/autkSpecKind';

// Re-exported so existing importers keep this module as their entry point
// while the implementations live in autkDataCompile.
export { SANDBOX_BACKEND_URL_TOKEN, requestedLayerTables };

// Browser-side wrapper: picks the base URL, then defers to the shared resolver.
function resolveDataSourceUrls(spec: any, forBackend = false): any {
    const base = forBackend
        ? SANDBOX_BACKEND_URL_TOKEN
        : (backendUrl() || 'http://localhost:5002');
    return resolveDataSourceUrlsWithBase(spec, base);
}
