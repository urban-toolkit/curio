/**
 * What a selection tag reads from its view (#662): the rows the view matches
 * a selection against, and the selection the view made last.
 *
 * A view hands over its rows here as it holds them: a Vega-Lite node the rows
 * it draws (whose positions or values its point selections name), an Autark
 * node the features of each layer it reads (whose positions its picks name, or
 * whose key values when the view names `selectFields`). Nothing is fetched
 * again. The flow records each view's latest selection as the view
 * reports it (`useSelectionTags`), so a tag added later starts from it.
 */
import { VisInteractionType } from "../../constants";
import { autkSelects, newestAutkSelect, selectsOfView, selectsOnLayer } from "../autkSelects";
import { isActiveSelect, matchSelections, type SelectDetail, type SelectionRows } from "../selectionMatch";
import {
  idColumns,
  isId,
  rowsHeldBy,
  selectedIds,
  selectionLayer,
  type SelectionId,
  type SelectionState,
  type SelectionTag,
} from "./selectionTags";
import { agentChangeOfSelect } from "./agentSelections";
import { isTileSelect, TILE_ID, tileSelectState } from "./tileSelections";

/** A view's rows: how to read them, and the columns they have. */
export interface ViewRows {
  rows: SelectionRows;
  columns: string[];
  /** Which of the node's inputs they are, from 0 as `input_<n>` counts them:
   * none for a node of one, and when the view cannot tell. */
  input?: number;
}

/** What a view answers with: the rows of *layer* (an Autark layer, by its
 * table name), or of the layer its picks come from when none is named. Null
 * while it holds none, before its first draw. */
export type ViewRowsProvider = (layer?: string) => ViewRows | null | Promise<ViewRows | null>;

/** Rows a selection picks: positions among a view's rows, in their order. */
export interface PickedRows extends ViewRows {
  picked: number[];
}

/** What the select *name* of a chart of several inputs picks, as *select*
 * holds it: rows of each input it picks some of, in the inputs' order. Null
 * for a chart of one input, and when the chart cannot tell. */
export type SelectPicks = (name: string, select: SelectDetail) => PickedRows[] | null;

export type ViewDetails = Record<string, SelectDetail>;

const providers = new Map<string, ViewRowsProvider>();
const picksOf = new Map<string, SelectPicks>();
const latest = new Map<string, ViewDetails>();

/** Hand over a view's rows, and what a chart's selects pick of each of its
 * inputs. Returns what takes them back, for an unmount. */
export function provideViewRows(nodeId: string, provider: ViewRowsProvider, picks: SelectPicks = () => null): () => void {
  providers.set(nodeId, provider);
  picksOf.set(nodeId, picks);
  return () => {
    if (providers.get(nodeId) !== provider) return;
    providers.delete(nodeId);
    picksOf.delete(nodeId);
  };
}

/** The rows the view *nodeId* holds: null when it holds none, and
 * `{ failed: true }` when it failed to hand them over. */
async function readViewRows(nodeId: string, layer?: string): Promise<ViewRows | null | { failed: true }> {
  const provider = providers.get(nodeId);
  if (!provider) return null;
  try {
    return (await provider(layer)) ?? null;
  } catch {
    return { failed: true };
  }
}

/** The rows the view *nodeId* holds, or null when it holds none. */
export async function viewRowsOf(nodeId: string, layer?: string): Promise<ViewRows | null> {
  const held = await readViewRows(nodeId, layer);
  return held && "failed" in held ? null : held;
}

/** Record the selection the view *nodeId* made last. */
export function recordViewSelection(nodeId: string, details: unknown): void {
  if (details && typeof details === "object") latest.set(nodeId, details as ViewDetails);
}

/** The selection the view *nodeId* made last, if it made one. */
export function latestViewSelection(nodeId: string): ViewDetails | undefined {
  return latest.get(nodeId);
}

/** Forget the selection the view *nodeId* made last: it was drawn again
 * without it (#884), so a tag added now starts from none. */
export function forgetViewSelection(nodeId: string): void {
  latest.delete(nodeId);
}

/** The reports of views built anew since, without the selections they tell. */
const outdated = new WeakSet<object>();

/** The view that told *details* last is built anew without them: no tag reads
 * them, however late the flow passes them on (`useSelectionTags`). */
export function outdateReport(details: object): void {
  outdated.add(details);
}

/** Whether the view that told *details* was built anew since, without them. */
export function isOutdatedReport(details: unknown): boolean {
  return typeof details === "object" && details !== null && outdated.has(details);
}

/**
 * The selects of *details* a tag reads: those of the view *view* (its `id`)
 * of an Autark node of several views, else all of them.
 */
function readBy(details: ViewDetails | undefined, view: string | undefined): ViewDetails | undefined {
  return view === undefined || details === undefined ? details : (selectsOfView(details, view) as ViewDetails);
}

/**
 * What the selection *details* of the view *nodeId* hold for a tag on
 * *column*, or on *column* of the node's view *view* (its `id`): its ids, or
 * how many there were. Null when the view holds no rows yet, so nothing can
 * be read. The tiles picked on a map are rows of no table: their ids are read
 * from the selection itself, by a tag on `tile_id`, and any other column holds
 * none of them.
 */
export async function selectionStateOf(
  nodeId: string,
  column: string,
  details: ViewDetails | undefined = latestViewSelection(nodeId),
  view?: string,
): Promise<SelectionState | null> {
  // An Autark node of several views sends one select per view, each on its
  // own table: the tag reads the newest's, or its view's, over that table's
  // rows.
  const read = readBy(details, view);
  const newest = newestAutkSelect(read);
  if (isTileSelect(newest)) return column === TILE_ID ? tileSelectState(newest) : { ids: [] };
  const layer = selectionLayer(read);
  const held = await viewRowsOf(nodeId, layer);
  if (!held) return null;
  return selectedIds(selectsOnLayer(read, layer), held.rows, column);
}

/**
 * The rows the ids *tag* holds pick in its view, the first *limit* of them in
 * the view's row order, with the view's columns: what a selection chip's hover
 * shows. Null while the view holds no rows, before its first draw, and
 * `{ unreadable: true }` when the view failed to hand them over. Where people
 * select a map's tiles (*ofTiles*), which are rows of no table, a tag on
 * `tile_id` shows its own first ids, drawn or not.
 */
export async function readSelectionRows(
  tag: SelectionTag,
  { ofTiles = false, limit = 3 }: { ofTiles?: boolean; limit?: number } = {},
): Promise<{ columns: string[]; rows: Record<string, unknown>[] } | { unreadable: true } | null> {
  if (ofTiles && tag.column === TILE_ID) {
    return { columns: [TILE_ID], rows: (tag.ids ?? []).slice(0, limit).map((id) => ({ [TILE_ID]: id })) };
  }
  const held = await readViewRows(tag.node, selectionLayer(readBy(latestViewSelection(tag.node), tag.view)));
  if (!held) return null;
  if ("failed" in held) return { unreadable: true };
  const rows = rowsHeldBy([tag], held.rows)
    .slice(0, limit)
    .map((index) => Object.fromEntries(held.columns.map((column) => [column, held.rows.value(index, column)])));
  return { columns: held.columns, rows };
}

/** The most keys a live selection names (`liveSelections`); it counts the rest. */
export const LIVE_SELECTION_KEYS = 200;

/**
 * One view's live selection, as an agent reads it beside its asker's message:
 * the view's node, the view (of an Autark node of several views, the view's
 * `id`), the column whose values name its rows, which of the node's `inputs`
 * the rows are of, from 0, how many rows it picks, and the keys of the first
 * of them. `inputs` is there for a node of several inputs whose view can tell:
 * the one a map's or a plot's table came on, and each that a chart's select
 * picks rows of. On a map whose tiles people select it says how many `tiles` in
 * place of rows, whose field is `tile_id`; one of more than a tag takes names
 * none of them.
 */
export interface LiveSelection {
  node: string;
  view?: string;
  field: string | null;
  inputs?: number[];
  rows?: number;
  tiles?: number;
  keys: SelectionId[];
}

/** The field a point selection over fields names its rows by: the first of
 * its first point's fields that the rows *picks* hold. A chart that stacks its
 * inputs can name columns of its own, such as a scenario's name, which none does. */
function pointField(select: SelectDetail, picks: readonly PickedRows[]): string | null {
  if (select.type !== VisInteractionType.POINT || !Array.isArray(select.data)) return null;
  const point = select.data.find((entry: unknown) => !!entry && typeof entry === "object" && !Array.isArray(entry));
  return Object.keys(point ?? {}).find((field) =>
    picks.some(({ rows, picked }) => picked.some((index) => rows.value(index, field) !== undefined))) ?? null;
}

/**
 * The selections of the details *details* that hold one, each with what it
 * reads: an Autark node's one per view, with the view's `id` and its table,
 * and a Vega-Lite chart's selects together, as a tag on it reads them, with
 * the name of the newest, which stands for them.
 */
function heldSelections(
  details: ViewDetails,
): Array<{ view?: string; layer?: string; name?: string; details: ViewDetails; select: SelectDetail }> {
  const autark = autkSelects(details);
  if (autark.length > 0) {
    return autark
      .filter(({ select }) => isActiveSelect(select))
      .map(({ key, view, select }) => ({
        ...(view !== null ? { view } : {}),
        ...(select.layerRef ? { layer: select.layerRef } : {}),
        details: { [key]: { ...select, priority: 1 } },
        select,
      }));
  }
  const active = Object.entries(details).filter(([, select]) => isActiveSelect(select));
  if (active.length === 0) return [];
  const newest = active.find(([, select]) => select.priority === 1);
  return [{ ...(newest ? { name: newest[0] } : {}), details, select: (newest ?? active[0])[1] }];
}

/** The values the rows *picks* hold in *field*, each once, in their order: the first *limit*. */
function keysAt(picks: readonly PickedRows[], field: string, limit: number): SelectionId[] {
  const keys: SelectionId[] = [];
  const seen = new Set<string>();
  for (const { rows, picked } of picks) {
    for (const index of picked) {
      if (keys.length >= limit) return keys;
      const value = rows.value(index, field);
      const key = `${typeof value}:${value}`;
      if (!isId(value) || seen.has(key)) continue;
      seen.add(key);
      keys.push(value);
    }
  }
  return keys;
}

/**
 * The live selection of each view on screen that holds one, from the latest
 * selection each view made (`recordViewSelection`), read over the rows the
 * view holds, or over those of each input a chart's select picks from
 * (`SelectPicks`): its key field is the field its points name, a point
 * selection over fields, else the column a new tag starts on (`idColumns`). A
 * view that holds no rows, such as one no longer on the canvas, has none. The
 * tiles selected on a map are rows of no table: the selection itself names
 * them. An agent's selection a view shows is no selection of the person's: it
 * is left out.
 */
export async function liveSelections(limit = LIVE_SELECTION_KEYS): Promise<LiveSelection[]> {
  const found: LiveSelection[] = [];
  for (const [node, details] of [...latest]) {
    for (const held of heldSelections(details)) {
      if (agentChangeOfSelect(held.select) !== null) continue;
      if (isTileSelect(held.select)) {
        if (!providers.has(node)) continue;
        const state = tileSelectState(held.select);
        found.push({
          node,
          ...(held.view !== undefined ? { view: held.view } : {}),
          field: TILE_ID,
          tiles: "ids" in state ? state.ids.length : state.count,
          keys: "ids" in state ? state.ids.slice(0, limit) : [],
        });
        continue;
      }
      const picks = (held.name === undefined ? null : picksOf.get(node)?.(held.name, held.select)) ?? await pickedIn(node, held);
      if (!picks) continue;
      const field = pointField(held.select, picks) ?? idColumns(picks[0].rows, picks[0].columns)[0] ?? null;
      const inputs = picks.flatMap(({ input }) => (input === undefined ? [] : [input]));
      found.push({
        node,
        ...(held.view !== undefined ? { view: held.view } : {}),
        field,
        ...(inputs.length > 0 ? { inputs } : {}),
        rows: picks.reduce((count, { picked }) => count + picked.length, 0),
        keys: field ? keysAt(picks, field, limit) : [],
      });
    }
  }
  return found;
}

/** What the selection *held* picks of the rows its view hands over, as one part; null while the view holds none. */
async function pickedIn(node: string, held: { layer?: string; details: ViewDetails }): Promise<PickedRows[] | null> {
  const view = await viewRowsOf(node, held.layer);
  if (!view) return null;
  const picked = [...new Set(matchSelections([{ details: held.details, priority: 1 }], view.rows))]
    .filter((index) => index >= 0 && index < view.rows.count)
    .sort((a, b) => a - b);
  return [{ ...view, picked }];
}

/** The columns of a view's rows that are its own: everything but what the
 * view adds (Vega's ids and Curio's row stamps are left out by `idColumns`). */
export function columnsOfRows(rows: readonly any[]): string[] {
  const first = rows.find((row) => row && typeof row === "object");
  return first ? Object.keys(first) : [];
}

/** Forget every view, between tests. */
export function resetViewSelections(): void {
  providers.clear();
  picksOf.clear();
  latest.clear();
}
