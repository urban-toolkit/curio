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
}

/** What a view answers with: the rows of *layer* (an Autark layer, by its
 * table name), or of the layer its picks come from when none is named. Null
 * while it holds none, before its first draw. */
export type ViewRowsProvider = (layer?: string) => ViewRows | null | Promise<ViewRows | null>;

export type ViewDetails = Record<string, SelectDetail>;

const providers = new Map<string, ViewRowsProvider>();
const latest = new Map<string, ViewDetails>();

/** Hand over a view's rows. Returns what takes them back, for an unmount. */
export function provideViewRows(nodeId: string, provider: ViewRowsProvider): () => void {
  providers.set(nodeId, provider);
  return () => {
    if (providers.get(nodeId) === provider) providers.delete(nodeId);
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
 * `id`), the column whose values name its rows, how many rows it picks, and
 * the keys of the first of them. On a map whose tiles people select it says
 * how many `tiles` in place of rows, whose field is `tile_id`; one of more than
 * a tag takes names none of them.
 */
export interface LiveSelection {
  node: string;
  view?: string;
  field: string | null;
  rows?: number;
  tiles?: number;
  keys: SelectionId[];
}

/** The field a point selection over fields names its points by: its first point's first field. */
function pointField(select: SelectDetail): string | null {
  if (select.type !== VisInteractionType.POINT || !Array.isArray(select.data)) return null;
  const point = select.data.find((entry: unknown) => !!entry && typeof entry === "object" && !Array.isArray(entry));
  return point ? Object.keys(point)[0] ?? null : null;
}

/**
 * The selections of the details *details* that hold one, each with what it
 * reads: an Autark node's one per view, with the view's `id` and its table,
 * and a Vega-Lite chart's selects together, as a tag on it reads them.
 */
function heldSelections(details: ViewDetails): Array<{ view?: string; layer?: string; details: ViewDetails; select: SelectDetail }> {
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
  const active = Object.values(details).filter((select) => isActiveSelect(select));
  if (active.length === 0) return [];
  return [{ details, select: active.find((select) => select.priority === 1) ?? active[0] }];
}

/** The values *rows* hold in *field* at the positions *picked*, each once, in row order: the first *limit*. */
function keysAt(rows: SelectionRows, picked: number[], field: string, limit: number): SelectionId[] {
  const keys: SelectionId[] = [];
  const seen = new Set<string>();
  for (const index of picked) {
    if (keys.length >= limit) break;
    const value = rows.value(index, field);
    const key = `${typeof value}:${value}`;
    if (!isId(value) || seen.has(key)) continue;
    seen.add(key);
    keys.push(value);
  }
  return keys;
}

/**
 * The live selection of each view on screen that holds one, from the latest
 * selection each view made (`recordViewSelection`), read over the rows the
 * view holds: its key field is the field its points name, a point selection
 * over fields, else the column a new tag starts on (`idColumns`). A view that
 * holds no rows, such as one no longer on the canvas, has none. The tiles
 * selected on a map are rows of no table: the selection itself names them. An
 * agent's selection a view shows is no selection of the person's: it is left
 * out.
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
      const view = await viewRowsOf(node, held.layer);
      if (!view) continue;
      const picked = [...new Set(matchSelections([{ details: held.details, priority: 1 }], view.rows))]
        .filter((index) => index >= 0 && index < view.rows.count)
        .sort((a, b) => a - b);
      const field = pointField(held.select) ?? idColumns(view.rows, view.columns)[0] ?? null;
      found.push({
        node,
        ...(held.view !== undefined ? { view: held.view } : {}),
        field,
        rows: picked.length,
        keys: field ? keysAt(view.rows, picked, field, limit) : [],
      });
    }
  }
  return found;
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
  latest.clear();
}
