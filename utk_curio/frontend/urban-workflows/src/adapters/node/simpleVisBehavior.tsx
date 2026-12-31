import React, { useCallback, useState, useEffect, useMemo, useRef, useSyncExternalStore } from 'react';
import { useEdges } from 'reactflow';
import { NodeBehaviorHook } from '../../registry/types';
import { NodeEmptyState } from '../../components/nodes/NodeEmptyState';
import { hasIncomingEdge, isTabularPayload, resolveNodeEmptyReason } from '../../utils/nodeEmptyState';
import { useGrammarInputState } from '../../hook/useGrammarInputState';
import { NodeType, VisInteractionType } from '../../constants';
import { useProvenanceContext } from '../../providers/ProvenanceProvider';
import type { IInteraction } from '../../providers/flow/flowTypes';
import { useFlowContext } from '../../providers/FlowProvider';
import { useAgentsDataflowId } from '../../providers/agents/useAgentsDataflowId';
import { useToastContext } from '../../providers/ToastProvider';
import { openDataflowId } from '../../services/dataflowReads';
import { refusalIn } from '../../services/refusedReads';
import { formatDate, mapTypes } from '../../utils/formatters';
import { ICodeDataContent } from '../../types';
import { everyImageColumn, resolveImageColumns } from '../../utils/imageColumns';
import { CopyButton } from '../../components/CopyButton';
import ImageCardGrid from './components/ImageCardGrid';
import FrameTabs from './components/FrameTabs';
import { RasterTab, TabTable } from './components/TabBodies';
import { bringsNothingNew } from '../../utils/restoredInput';
import { toRows } from '../../utils/rowSource';
import { unwrapValueEnvelopes } from '../../utils/sandboxEnvelope';
import {
  inputsOf,
  inputTabsAtOnce,
  previewedInput,
  readInputTabs,
  tabsInAll,
  type InputRead,
  type InputReadOptions,
} from '../../utils/inputTabs';
import { tabNumbers } from '../../utils/poolNumbers';
import { poolTabKind, type PoolTabKind } from '../../utils/poolTabs';
import {
  registerNodeSettingWriter,
  registerNodeWidgetWriter,
  withDeclaredWidgetValues,
} from '../../utils/nodeSettingsWriters';
import nodeSettings from '../../contracts/nodeSettings.json';
import { selectionsForTable, type ViewTable } from '../../utils/autkSelects';
import {
  columnRows,
  featureRows,
  matchSelections,
  objectRows,
  type IncomingSelection,
  type SelectDetail,
} from '../../utils/selectionMatch';
import {
  CARD_SELECT,
  PLAYER_SELECT,
  TIME_COLUMN_WIDGET,
  latestSelect,
  playedRange,
  playerSelect,
  timeColumnOf,
} from '../../utils/playerSelection';
import { tryGetNodeDescriptor } from '../../registry/nodeRegistry';
import { normalizeWidgets, type WidgetDef } from '../../utils/widgets/widgetModel';
import { SimpleViewTimeColumn } from './SimpleViewTimeColumn';

/** The widgets Simple View's own controls draw: its Time column, set from
 *  its Widgets tab, has no row of the editor's (NodeEditor's `ownWidgets`). */
const OWN_WIDGETS = [TIME_COLUMN_WIDGET];

/** The picker's label, and its word for every image column, which an agent's
 *  review card and the backend say the setting in too
 *  (contracts/nodeSettings.json). */
const IMAGE_COLUMN_LABEL = nodeSettings.simpleVis.settings.imageColumn;
const ALL_IMAGE_COLUMNS_WORD = nodeSettings.simpleVis.all;

function buildTableRows(parsedOutput: ICodeDataContent): any[] {
  // Was a fourth copy of the same column-major flatten; see utils/rowSource.
  return toRows(parsedOutput as any);
}

/** Sentinel for "show every image column", the default. */
export const ALL_IMAGE_COLUMNS = 'all';

function toDisplayString(input: any): string {
  // The payload's own envelope, whatever its type, then the ones the sandbox
  // puts around each element of a list (#516).
  const value = unwrapValueEnvelopes(input?.data !== undefined ? input.data : input);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** The node's persisted image-column choice; see the picker below. */
export function resolveImageColumnChoice(data: any): string {
  const raw = data?.simpleVis?.imageColumn;
  const trimmed = typeof raw === 'string' ? raw.trim() : '';
  return trimmed || ALL_IMAGE_COLUMNS;
}

/**
 * How the view reads its inputs, as a Data Pool does (utils/inputTabs), but
 * for the rows an input carries, which it shows as they came: a Data Pool's,
 * with the flags a selection set on them, which light the view's cards.
 */
const READ: InputReadOptions = { asCarried: true };

/** What the view shows of its inputs. */
interface InputView {
  /** Its inputs, each as the view was handed it. */
  inputs: any[];
  /** Their tabs, in order: a tab per table, layer, raster or value. */
  tabs: any[];
  /** The number of each tab, those of tables with no rows counted, as a Data Pool titles its own. */
  numbers: number[];
  /** What each tab's text reads: its own data, else what was read of its input. */
  values: any[];
  /** Whether what was read of an input is a table, rows or none. */
  tabular: boolean;
}

const NO_VIEW: InputView = { inputs: [], tabs: [], numbers: [], values: [], tabular: false };

function viewOf(input: any, reads: InputRead[]): InputView {
  const { tabs, noRows } = tabsInAll(input, reads);
  return {
    inputs: reads.map((read) => read.input),
    tabs,
    numbers: tabNumbers(tabs.length, noRows),
    values: reads.flatMap((read) => read.tabs.map((tab) => (tab?.data !== undefined ? tab : read.read))),
    tabular: reads.some((read) => isTabularPayload(read.read)),
  };
}

/**
 * What to render of the tab at *open* of *view*: a table, as image cards when
 * its rows hold images; a raster, which says it is one; or a value, as its
 * text.
 *
 * Rows come first and the mode follows from them. That ordering is the fix for
 * #276: the previous check read `input.data.image_id`, a DataFrame *column
 * map*, so a GeoDataFrame, whose columns live under `features[i].properties`,
 * could never be images however it was shaped, and a column of image URLs had
 * no path at all. `buildTableRows` already flattened both shapes; now one
 * answer serves the table, the images and the interaction flags alike.
 */
function deriveTab(view: InputView, open: number): {
  kind: PoolTabKind;
  rows: any[];
  /** A table's columns' dtypes, which its envelope names (`schema`). */
  dtypes?: Record<string, string>;
  imageColumns: string[];
  textContent: string;
} {
  const tab = view.tabs[open];
  const kind = poolTabKind(tab);
  const rows = tab !== undefined && kind === 'table' ? buildTableRows(tab) : [];
  return {
    kind,
    rows,
    dtypes: kind === 'table' ? tab?.schema : undefined,
    imageColumns: resolveImageColumns(rows),
    textContent: tab !== undefined && kind === 'value' ? toDisplayString(view.values[open]) : '',
  };
}

/**
 * The view's outcome: what was read of its input, and with several inputs, a
 * bundle of what was read of each.
 */
function outcomeOf(input: any, reads: InputRead[]): any {
  if (reads.length === 1) return reads[0].read;
  // None was read from its artifact: the input is what was read.
  if (reads.every((read) => read.read === read.input)) return input;
  return { dataType: 'outputs', data: reads.map((read) => read.read) };
}

/** What a view holds of the selections it receives before one reaches it. */
const NONE_RECEIVED: IInteraction[] = [];

/**
 * The selections a view receives (`data.interactions`), from the views linked
 * to it and its own back, which its body reads as they change. The body itself
 * stays as it was: NodeEditor opens a node's output whenever its body changes,
 * and a selection made in another view leaves the node on the tab it shows.
 */
interface Received {
  get: () => IInteraction[];
  subscribe: (listener: () => void) => () => void;
  /** Whether *selection* can light rows of the tab at *open*: the view's own, a clicked card, is a row of the tab it was clicked on. */
  reaches: (selection: IInteraction, open: number) => boolean;
}

/** A tab's selections: the view's, and the tab at *open* of its *tabs*. */
interface TabReceived {
  received: Received;
  tabs: any[];
  open: number;
}

/** The tables of *tabs*, by the names a pick on a map gives them. */
const tablesOf = (tabs: any[]): ViewTable[] => tabs.map((tab) => ({ name: tab?.layerName, held: Object(tab) }));

/** A tab's rows, read one at a time. */
const rowsOfTab = (tab: any) => (tab.dataType === 'geodataframe' ? featureRows(tab.data) : columnRows(tab.data));

/**
 * The selections *received* holds, read again whenever they change, as the
 * open tab matches them: a card clicked on another tab lights none of its
 * rows, nor does a pick by row on another tab's table, unless it holds the same
 * ones (utils/autkSelects `selectionsForTable`).
 */
function useReceived({ received, tabs, open }: TabReceived): IncomingSelection[] {
  const held = useSyncExternalStore(received.subscribe, received.get);
  return useMemo(
    () => selectionsForTable(held.filter((selection) => received.reaches(selection, open)), tablesOf(tabs), open, rowsOfTab),
    [held, tabs, open],
  );
}

/**
 * A table's tab (adapters/node/components/TabBodies) that lights the rows the
 * selections the view receives pick, as a chart linked to another lights them.
 */
function LitTabTable({ received, tabs, open, ...table }: TabReceived & React.ComponentProps<typeof TabTable>) {
  const selections = useReceived({ received, tabs, open });
  return <TabTable {...table} selections={selections} />;
}

/**
 * Each row's flag, '1' to light its card: a selection the view receives
 * picks it, matched as a chart matches one (utils/selectionMatch), or a Data
 * Pool flagged it (*flags*).
 */
function litFlags(selections: IncomingSelection[], rows: any[], flags: string[]): string[] {
  if (selections.length === 0) return flags;
  const picked = new Set(matchSelections(selections, objectRows(rows)));
  return flags.map((flag, index) => (flag === '1' || picked.has(index) ? '1' : '0'));
}

/** The cards of a tab, each lit as `litFlags` says. */
function LitCards({ received, tabs, open, rows, interacted, ...cards }: TabReceived & React.ComponentProps<typeof ImageCardGrid>) {
  const selections = useReceived({ received, tabs, open });
  const lit = useMemo(() => litFlags(selections, rows, interacted), [selections, rows, interacted]);
  return <ImageCardGrid {...cards} rows={rows} interacted={lit} />;
}

export const useSimpleVisBehavior: NodeBehaviorHook = (data, nodeState) => {
  // Which of the empty states this is depends on whether anything is wired in,
  // which only the graph knows.
  const edges = useEdges();
  const connected = hasIncomingEdge(edges, data.nodeId);
  // Whether the node feeding it ran and failed, asked as the Data Pool asks it
  // (#347); on a dashboard, a viewer's run making the rows, or why it stopped
  // before them, and how far the downloads of the steps above have come.
  const { upstreamErrored, upstreamRunning, upstreamStopped, upstreamDownloads, onDashboard } = useGrammarInputState(data.nodeId);
  // A fresh list each render: the content below changes with what it says.
  const downloadsSaid = upstreamDownloads.join("\n");
  // Lazy init: if input is already present on mount seed the view so the
  // first render already produces a contentComponent. Inputs that carry
  // their rows show at once, as their tabs; the effect reads those that name
  // their artifact.
  const initial = useMemo(() => inputTabsAtOnce(inputsOf(data.input), READ), []);
  // The view's inputs and their tabs, and the open one, which the view shows.
  const [view, setView] = useState<InputView>(() => (initial ? viewOf(data.input, initial) : NO_VIEW));
  const [openTab, setOpenTab] = useState<number>(0);
  const viewRef = useRef<InputView>(view);
  const openTabRef = useRef<number>(0);
  const [interactions, setInteractions] = useState<Record<string, SelectDetail>>({});
  const interactionsRef = useRef(interactions);
  const dataInputBypass = useRef(false);
  // While the rows of the input that just arrived are read (a fetch of its
  // artifact): the body says what it shows is coming, not that the input is
  // not a table. Told in the render that brings the input, not an effect
  // after it: an input is read once the read of it, the latest, has ended.
  // The one the node mounted with is read already when its first view above
  // holds its tabs; one that names its artifact is read as a later one is.
  const [readInput, setReadInput] = useState<unknown>(() => (initial ? data.input : null));
  const latestInputRef = useRef<unknown>(data.input);
  const reading = data.input != null && data.input !== '' && data.input !== readInput;

  // A select of this view made the latest of its selects (utils/playerSelection),
  // which the flow sends over its interaction edges: a click on a card, or
  // what a card's player has played.
  const tellSelect = useCallback((name: string, select: SelectDetail) => {
    const next = latestSelect(interactionsRef.current, name, select);
    interactionsRef.current = next;
    setInteractions(next);
  }, []);

  const { nodeExecProv } = useProvenanceContext();
  const { workflowNameRef, updateDataNode } = useFlowContext();
  // The node's data as it is now, which the writes and the player's tell below
  // read: through a ref, so they keep their identity, and so does the view's
  // body, whatever the node's data becomes.
  const dataRef = useRef(data);
  dataRef.current = data;
  // The dataflow the cards read a collection's files through, as the canvas's
  // Data Catalog lists them (`useAgentsDataflowId`): on an invited editor's
  // canvas, the owner's, whose collections the editor's runs load. For anyone
  // else, the one the page opened, whose results the cards show.
  const dataflowId = useAgentsDataflowId() ?? openDataflowId();
  const { showToast } = useToastContext();
  // The read of the input that arrived last, until it ends: what a run that
  // asks the view waits for (`untilHandedOn`, below).
  const readingRef = useRef<Promise<void> | null>(null);

  // The selections the view receives, which its body lights (`Received`): it
  // hands them on to no view, writes them on none of its rows, and tells the
  // flow nothing of them. Its own among them, which the flow hands back
  // (providers/flow/interactionRoutes), is the card clicked last, a row of the
  // tab that was open.
  const receivedRef = useRef<IInteraction[]>(Array.isArray(data.interactions) ? data.interactions : NONE_RECEIVED);
  const clickedTabRef = useRef<number>(0);
  const receiversRef = useRef(new Set<() => void>());
  const received = useMemo<Received>(() => ({
    get: () => receivedRef.current,
    subscribe: (listener) => {
      receiversRef.current.add(listener);
      return () => {
        receiversRef.current.delete(listener);
      };
    },
    reaches: ({ nodeId }, open) => nodeId !== dataRef.current.nodeId || open === clickedTabRef.current,
  }), []);
  useEffect(() => {
    const next = Array.isArray(data.interactions) ? data.interactions : NONE_RECEIVED;
    if (next === receivedRef.current) return;
    receivedRef.current = next;
    receiversRef.current.forEach((listener) => listener());
  }, [data.interactions]);

  /** Shows *next*, the tab open at its place still open when *next* has one
   *  there, as a Data Pool's is, else its first. */
  const show = useCallback((next: InputView) => {
    const open = openTabRef.current < next.tabs.length ? openTabRef.current : 0;
    viewRef.current = next;
    openTabRef.current = open;
    setView(next);
    setOpenTab(open);
  }, []);

  // A click on a tab shows it. A player that plays in the tab it leaves
  // closes, which takes its range away.
  const selectTab = useCallback((key: string) => {
    const index = Number(key);
    if (!Number.isInteger(index) || index < 0 || index >= viewRef.current.tabs.length) return;
    openTabRef.current = index;
    setOpenTab(index);
  }, []);

  useEffect(() => {
    const handleInput = async () => {
      // The input the node mounted with is read too: it can reach the node
      // before the node mounts, as a dashboard's saved output reaches a tile,
      // and its first view above cannot read an artifact. It is no new run, so
      // it is filed in no provenance and sent no further, as a later input is.
      const arrived = dataInputBypass.current;
      dataInputBypass.current = true;
      if (data.input == null || data.input === '') return;

      const input = data.input;
      const isRun = arrived && !bringsNothingNew(input, latestInputRef.current);
      latestInputRef.current = input;
      try {
        const startTime = formatDate(new Date());
        const typesInput = input.dataType ? [input.dataType] : [];

        // Each input, one per wired circle, read as a Data Pool reads it.
        let reads: InputRead[];
        try {
          reads = await readInputTabs(inputsOf(input), READ);
        } catch (err) {
          if (latestInputRef.current !== input) return;
          // A read the server refused in words says them; any other, these.
          showToast(refusalIn(err) ?? 'Error fetching data. Please try again.', 'error');
          return;
        }
        // A read that ends after a newer input arrived shows nothing, hands
        // nothing on and sets no outcome: the newer input's rows stay.
        if (latestInputRef.current !== input) return;
        if (reads.some((read) => read.failed)) {
          showToast('Error fetching data. Please try again.', 'error');
          return;
        }

        if (isRun) {
          nodeExecProv(startTime, startTime, workflowNameRef.current, data.nodeId, mapTypes(typesInput), mapTypes(typesInput), '');
        }

        show(viewOf(input, reads));

        // Downstream first, then the outcome: the outcome is what tells a Run All
        // this node is done, and the nodes it feeds must have the rows by then.
        // With several inputs, the bundle of them goes on.
        if (arrived && typeof data.outputCallback === 'function') {
          data.outputCallback(data.nodeId, input);
        }
        nodeState.setOutput({ code: 'success', content: outcomeOf(input, reads) });
      } finally {
        // A failed read ends it too: the body then says what it has.
        if (latestInputRef.current === input) setReadInput(input);
      }
    };

    readingRef.current = handleInput();
  }, [data.input]);

  // The view has no Play, so a run that asks it waits for this instead: its
  // rows on their way to the nodes it feeds. A run on the server ends with the
  // step that makes the view's input, and the page asks the view in the render
  // that brings it. Counted done then, the run asked the Spatial Join below
  // before the rows landed, and the join had no input_0 to join.
  const untilHandedOn = useCallback(async () => {
    // A newer input that arrived meanwhile is read before the run goes on.
    while (readingRef.current) {
      const read = readingRef.current;
      try {
        await read;
      } catch {
        // A read that failed hands nothing on: nothing is left to wait for.
      }
      if (readingRef.current === read) readingRef.current = null;
    }
  }, []);

  useEffect(() => {
    if (typeof data.interactionsCallback === 'function') {
      data.interactionsCallback(interactions, data.nodeId);
    }
  }, [interactions]);

  // The open tab, as it shows: derived once per view and tab, so its rows keep
  // their identity, and so do the cards' flags and the body.
  const { kind, rows, dtypes, imageColumns, textContent } = useMemo(() => deriveTab(view, openTab), [view, openTab]);
  // The input the server previews for the open tab, when the tab is the one
  // frame its input names (utils/inputTabs).
  const previewed = previewedInput(view.inputs, view.tabs, openTab, READ);

  // A card is a row, so the index sent downstream is the row index. It used to
  // be the position in a flattened image list, which only matched when every
  // cell held exactly one image.
  const clickRow = useCallback((rowIndex: number) => {
    clickedTabRef.current = openTabRef.current;
    tellSelect(CARD_SELECT, {
      type: VisInteractionType.POINT,
      data: [rowIndex],
      source: NodeType.VIS_SIMPLE,
    } as SelectDetail);
  }, [tellSelect]);

  // The Time column's widget: the node's own, else its template's, for a node
  // that holds none yet. The built-in Simple View's template names t_s, and a
  // saved copy's the column of the node it was saved from.
  const timeWidget: WidgetDef | undefined = [
    ...normalizeWidgets((data as any).widgets),
    ...(tryGetNodeDescriptor((data as any).nodeType)?.widgets ?? []),
  ].find((widget) => widget.name === TIME_COLUMN_WIDGET);
  const timeWidgetRef = useRef(timeWidget);
  timeWidgetRef.current = timeWidget;

  // The column the player's range names in the views linked to this one: the
  // one its Time column's field shows (utils/playerSelection).
  const timeColumn = timeColumnOf(timeWidget);

  // What a card's player has played, from its file's start to where it
  // stands, as an interval on the Time column; one that holds nothing once it
  // closes. A selection this view receives moves no player. The column is
  // read as it tells, so a new value changes no callback the view's body
  // holds: NodeEditor would take a new body for a new run and leave the
  // Widgets tab the value was set on.
  const played = useCallback((row: Record<string, unknown>, at: number | null) => {
    tellSelect(PLAYER_SELECT, playerSelect(at === null ? null : playedRange(row, at), timeColumnOf(timeWidgetRef.current)));
  }, [tellSelect]);

  // A Time column set while a player holds a range moves the range to it at
  // once, at the priority it holds: the linked views light their rows by the
  // new column without waiting for the player to tell its time again.
  useEffect(() => {
    const held = interactionsRef.current[PLAYER_SELECT];
    const [column] = Object.keys(held?.data ?? {});
    if (!held || column === undefined || column === timeColumn) return;
    const next = { ...interactionsRef.current, [PLAYER_SELECT]: { ...held, data: { [timeColumn]: held.data[column] } } };
    interactionsRef.current = next;
    setInteractions(next);
  }, [timeColumn]);

  // Written back by a linked Data Pool, onto the row itself for both frame
  // shapes, so this no longer has to know which shape it came from.
  const interacted = useMemo(
    () => rows.map((row) => (row?.interacted === '1' ? '1' : '0')),
    [rows],
  );

  const choice = resolveImageColumnChoice(data);
  // The columns the cards show, and those the picker offers. With none picked,
  // both are the ones the view resolves by itself. Once one is picked, by a
  // person or an agent, any column that holds images may be, `image_url` beside
  // its `thumbnail` too, and the picker names it, so that a person can undo it.
  const { shownImageColumns, offeredImageColumns } = useMemo(() => {
    if (choice === ALL_IMAGE_COLUMNS) return { shownImageColumns: imageColumns, offeredImageColumns: imageColumns };
    const holding = everyImageColumn(rows);
    // A pinned column that holds none in the current frame falls back to all,
    // rather than rendering an empty node and blaming the data.
    return holding.includes(choice)
      ? { shownImageColumns: [choice], offeredImageColumns: holding }
      : { shownImageColumns: imageColumns, offeredImageColumns: [...holding, choice] };
  }, [choice, rows, imageColumns]);

  // All clears the setting: the node shows every image column, as one that
  // never picked a column does. A dataflow saved before keeps the word "all",
  // which the node still reads as every column.
  const pickColumn = useCallback(
    (value: string) => {
      const current = dataRef.current as any;
      const simpleVis = { ...current.simpleVis };
      if (value === ALL_IMAGE_COLUMNS) delete simpleVis.imageColumn;
      else simpleVis.imageColumn = value;
      updateDataNode(current.nodeId, { ...current, simpleVis });
    },
    [updateDataNode],
  );

  // A Time column set on the Widgets tab is the node's, as a pick of its image
  // column is: kept in its widgets, saved with it, and run by nothing, since
  // it changes no rows the view hands on. A node with no widget of it yet
  // takes its template's, with the value set.
  const setTimeColumn = useCallback(
    (value: string) => {
      const current = dataRef.current as any;
      const template = timeWidgetRef.current ? [timeWidgetRef.current] : [];
      const next = withDeclaredWidgetValues(normalizeWidgets(current.widgets), { [TIME_COLUMN_WIDGET]: value }, template);
      updateDataNode(current.nodeId, { ...current, widgets: next });
    },
    [updateDataNode],
  );
  // An agent's applied change sets the Time column as the field does
  // (utils/nodeSettingsWriters): the same write, which runs nothing.
  const setTimeColumnRef = useRef(setTimeColumn);
  setTimeColumnRef.current = setTimeColumn;
  useEffect(
    () => registerNodeWidgetWriter(data.nodeId, TIME_COLUMN_WIDGET, (value) =>
      setTimeColumnRef.current(typeof value === 'string' ? value : '')),
    [data.nodeId],
  );

  // The Time column's field, the node's own control: on its Widgets tab, and
  // on its dashboard tile, read-only there as every text widget is.
  const timeWidgetKey = JSON.stringify(timeWidget ?? null);
  const controlsComponent = useMemo<React.ReactNode | undefined>(
    () => (timeWidget
      ? <SimpleViewTimeColumn widget={timeWidget} onCommit={setTimeColumn} dashboard={onDashboard} />
      : undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [timeWidgetKey, setTimeColumn, onDashboard],
  );

  // An agent's applied change picks the column as the picker does
  // (utils/nodeSettingsWriters); one that names no column picks All.
  const pickColumnRef = useRef(pickColumn);
  pickColumnRef.current = pickColumn;
  useEffect(
    () => registerNodeSettingWriter(data.nodeId, 'simpleVis', (setting) =>
      pickColumnRef.current(setting.imageColumn || ALL_IMAGE_COLUMNS)),
    [data.nodeId],
  );

  // Memoize so the JSX reference is stable across re-renders. NodeEditor
  // auto-switches to the "output" tab whenever `contentComponent` changes
  // identity, so without this any re-render (e.g. React Flow deselecting the
  // node on a pane click) would yank the user out of the code editor.
  const contentComponent = useMemo<React.ReactNode | undefined>(() => {
    // Inputs that hold more than one tab: the tabs, as a Data Pool's, above
    // the open one. One tab shows alone, with no strip.
    const inTabs = (body: React.ReactNode) => (view.tabs.length > 1 ? (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        <FrameTabs tabs={view.tabs} numbers={view.numbers} activeKey={String(openTab)} onSelect={selectTab} testId="simple-view-tabs" />
        <div style={{ flex: 1, minHeight: 0 }}>{body}</div>
      </div>
    ) : body);
    if (kind === 'table' && rows.length > 0 && shownImageColumns.length > 0) {
      return inTabs(
        <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
          {(imageColumns.length > 1 || choice !== ALL_IMAGE_COLUMNS) && (
            <label
              className="nodrag"
              style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '4px 8px', fontSize: 11 }}
            >
              <span>{IMAGE_COLUMN_LABEL}</span>
              <select
                aria-label={IMAGE_COLUMN_LABEL}
                data-curio-image-column="true"
                value={choice}
                onChange={(e) => pickColumn(e.target.value)}
                style={{ fontSize: 11 }}
              >
                <option value={ALL_IMAGE_COLUMNS}>{ALL_IMAGE_COLUMNS_WORD}</option>
                {offeredImageColumns.map((column) => (
                  <option key={column} value={column}>{column}</option>
                ))}
              </select>
            </label>
          )}
          <div style={{ flex: 1, minHeight: 0 }}>
            <LitCards
              received={received}
              tabs={view.tabs}
              open={openTab}
              nodeId={data.nodeId}
              rows={rows}
              imageColumns={shownImageColumns}
              interacted={interacted}
              onClickRow={clickRow}
              dataflowId={dataflowId}
              onPlayed={played}
            />
          </div>
        </div>,
      );
    }
    if (kind === 'table' && rows.length > 0) {
      // The table a Data Pool shows a tab in (adapters/node/components/TabBodies):
      // the server's preview of the frame its input names, else its rows, the
      // rows a linked view picks among them lit.
      return inTabs(
        <div style={{ height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden', minHeight: 0, minWidth: 0 }}>
          <LitTabTable
            received={received}
            tabs={view.tabs}
            open={openTab}
            key={openTab}
            outputTable={rows}
            dtypes={dtypes}
            selectionShown={false}
            data={{ nodeId: data.nodeId, input: previewed }}
          />
        </div>,
      );
    }
    if (kind === 'raster') {
      return inTabs(<RasterTab tab={view.tabs[openTab]} />);
    }
    if (kind === 'value' && textContent) {
      // This pane is where an upstream error's text lands, so it is the string
      // a user most often needs to hand to an agent (#267). `.react-flow__node`
      // sets `user-select: none` so a drag pans the node, which made it
      // unselectable; `nodrag` releases the gesture and `userSelect` re-enables
      // the selection, the same pairing CodeEditor's output pane uses. `nowheel`
      // because the pane scrolls horizontally on its own.
      return inTabs(
        <div style={{ position: 'relative', height: '100%' }}>
          {/* Floated over the pane rather than above it: the node body is
              short, and a header row would cost a line of the text itself. */}
          <div
            className="nodrag"
            style={{ position: 'absolute', top: 4, right: 4, zIndex: 1 }}
          >
            <CopyButton value={textContent} label="Copy text" />
          </div>
          <pre
            className="nodrag nowheel"
            data-curio-node-text="true"
            style={{
              margin: 0,
              padding: '8px',
              fontSize: '12px',
              overflowX: 'auto',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-all',
              userSelect: 'text',
              cursor: 'text',
            }}
          >
            {textContent}
          </pre>
        </div>,
      );
    }
    // Every branch above requires actual content, so this is reached whenever
    // there is none, where it used to return `undefined` and UniversalNode
    // rendered nothing at all (#224). An empty table was the same defect
    // wearing a table: it drew an empty <Table> and looked like a node that
    // had failed.
    const reason = resolveNodeEmptyReason({
      connected,
      upstreamErrored,
      upstreamRunning,
      upstreamStopped,
      hasInput: data.input != null && data.input !== '',
      reading,
      onDashboard,
      // A tab that is a table with no rows says so. With no tab, what was
      // read of the inputs says whether they were tables whose layers held no
      // rows, or a payload the view cannot show.
      tabular: view.tabs.length > 0 ? kind === 'table' : view.tabular || isTabularPayload(data.input),
      rowCount: rows.length,
    }) ?? 'not-tabular';
    return inTabs(
      <NodeEmptyState
        reason={reason}
        hint={reason === 'upstream-stopped' ? upstreamStopped ?? undefined : undefined}
        progress={reason === 'upstream-running' ? upstreamDownloads : undefined}
      />,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, openTab, kind, rows, dtypes, imageColumns, shownImageColumns, offeredImageColumns, choice, interacted, textContent, previewed, data.nodeId, data.input, connected, upstreamErrored, upstreamRunning, upstreamStopped, downloadsSaid, reading, onDashboard, clickRow, played, pickColumn, selectTab, received]);

  return {
    contentComponent,
    controlsComponent,
    ownWidgets: OWN_WIDGETS,
    // No Play: the editor's send-code callback reaches no header, so the node
    // shows no Play, run status or Save output toggle.
    setSendCodeCallbackOverride: (_: any) => {},
    untilHandedOn,
  };
};
