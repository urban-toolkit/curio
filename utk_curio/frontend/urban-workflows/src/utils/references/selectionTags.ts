/**
 * Selection tags (#662): a view's current selection, read by a node's code as
 * `[!! selection name !!]`.
 *
 * A tag belongs to the node whose code reads it, and names the view (a
 * Vega-Lite or Autark node) and the column whose values identify the rows. It
 * holds the ids of the rows the view's latest selection picks, so the saved
 * dataflow carries them (`metadata.selections`) and every run reads the same
 * ids: the browser, a run on the server and the headless runner. A new
 * selection writes new ids, and the node's run key changes with them.
 *
 * The ids are values of a column of the view's rows, never a position or
 * Vega's `_vgsid_`: a node reads its own upstream artifact, where those mean
 * nothing.
 *
 * In a shared dataflow a tag also names the tab whose selection wrote it, by
 * the tab's id in the dataflow's room (`tab`), so a view drawn again in
 * another person's tab leaves it (`useSelectionTags`). An emptied tag names
 * no tab.
 *
 * Kept in sync with `normalize_selections` and `SELECTION_ID_CAP` in
 * `utk_curio/backend/app/execution/code_references.py`.
 */
import { autkSelectionLayer } from "../autkSelects";
import { WIDGET_NAME_RE } from "../widgets/widgetModel";
import { isActiveSelect, matchSelections, VIEW_COLUMNS, type SelectDetail, type SelectionRows } from "../selectionMatch";

/** The most ids one tag holds. A selection that picks more is refused, with a
 * message that says so. Kept in sync with `SELECTION_ID_CAP` in
 * `code_references.py` and `maxItems` in `docs/schemas/trill.v1.json`. */
export const SELECTION_ID_CAP = 10000;

/** The columns that identify rows wherever Curio's OpenStreetMap layers go,
 * first the one a new tag or Map Editor node starts on: a building's
 * `building_id`, which names every part of it, then the feature's `osm_id`. */
export const STABLE_ID_COLUMNS = ["building_id", "osm_id"] as const;

export type SelectionId = string | number;

export interface SelectionTag {
  /** What the code's `[!! selection name !!]` references name. */
  name: string;
  /** The id of the view node whose selection it reads. */
  node: string;
  /**
   * The `id` of the view of that node it reads, an Autark node of several
   * views ("Node · heights"); none, the node's newest selection.
   */
  view?: string;
  /** The column whose values identify the selected rows. */
  column: string;
  /** The ids of the selected rows, each once, in row order. */
  ids?: SelectionId[];
  /** In place of `ids`, when the selection holds more than SELECTION_ID_CAP. */
  count?: number;
  /**
   * The tab whose selection wrote it, by the tab's id in the dataflow's room
   * (its presence's client id); none for a tag no tab's selection wrote, and
   * for an emptied one.
   */
  tab?: number;
}

/** What a selection holds for one tag: its ids, or how many there were. */
export type SelectionState = { ids: SelectionId[] } | { count: number };

const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

/** What marks a selection a view tells the flow as it draws, with nobody
 * selecting: the one a chart drawn again put back from its tags (#884,
 * `hook/useVega`), a brush its spec starts with, one it holds over new rows,
 * or one the draw took off. No new selection of a person's. */
export const DRAWN_AGAIN = "drawnAgain";

/** What marks a selection a view leaves to the views linked to it, its own rows
 * keeping the marks they have: a chart's zoom, one made in a plot that shows
 * only selected rows (`hook/useVega`), and what a Simple View's player played. */
export const FOR_OTHERS = "forOthers";

/** The newest select of *details*: the one at priority 1. */
function newestSelectOf(details: unknown): any {
  if (!details || typeof details !== "object") return undefined;
  return Object.values(details as Record<string, any>).find((select) => select?.priority === 1);
}

/** Whether the newest select of *details* is one its view told as it drew. */
export function isDrawnAgainReport(details: unknown): boolean {
  return newestSelectOf(details)?.[DRAWN_AGAIN] === true;
}

/** Whether the newest select of *details* is one its view leaves to the others. */
export function isForOthers(details: unknown): boolean {
  return newestSelectOf(details)?.[FOR_OTHERS] === true;
}

/** Whether the newest select of *details* holds a selection, whatever the others hold. */
export function selectsNow(details: unknown): boolean {
  return isActiveSelect(newestSelectOf(details));
}

/** Whether a view told *details* by itself: it only declares its selects, or
 * tells one as it draws. */
export function isToldByItself(details: unknown): boolean {
  return !isNewSelection(details) || isDrawnAgainReport(details);
}

/**
 * The well-formed tags in *raw* (a spec's `metadata.selections`), one per
 * name. A tag holds a list of ids, or a count in their place, names the view
 * of its node it reads when it reads one, and the tab that wrote it when one
 * did. Kept in sync with `normalize_selections` in `code_references.py`.
 */
export function normalizeSelections(raw: unknown): SelectionTag[] {
  if (!Array.isArray(raw)) return [];
  const out: SelectionTag[] = [];
  const seen = new Set<string>();
  for (const entry of raw) {
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) continue;
    const e = entry as Record<string, unknown>;
    const name = typeof e.name === "string" ? e.name : "";
    if (!WIDGET_NAME_RE.test(name) || seen.has(name)) continue;
    if (typeof e.node !== "string" || e.node === "") continue;
    if (typeof e.column !== "string" || e.column === "") continue;
    const tag: SelectionTag = {
      name,
      node: e.node,
      ...(typeof e.view === "string" && e.view !== "" ? { view: e.view } : {}),
      column: e.column,
    };
    if (Array.isArray(e.ids)) tag.ids = [...(e.ids as SelectionId[])];
    else if (isCount(e.count)) tag.count = e.count;
    else continue;
    if (isCount(e.tab)) tag.tab = e.tab;
    seen.add(name);
    out.push(tag);
  }
  return out;
}

/** How many ids *tag* holds, or held when it was refused for holding too many. */
export function selectionSize(tag: SelectionTag): number {
  return Array.isArray(tag.ids) ? tag.ids.length : tag.count ?? 0;
}

/** Whether *tag* holds more ids than a tag takes. */
export function isOverCap(tag: SelectionTag): boolean {
  return !Array.isArray(tag.ids) || tag.ids.length > SELECTION_ID_CAP;
}

/** What a tag holding *size* ids, more than it takes, says, of rows and of map
 * tiles alike. A run that reads it stops with this message too
 * (`codeReferences.ts`). */
export function overCapText(size: number): string {
  return (
    `the selection holds ${size} ids, more than the ${SELECTION_ID_CAP} a selection tag takes. `
    + "Select fewer in its view."
  );
}

/** Whether *value* can be a row's id: a text, or a finite number. */
export const isId = (value: unknown): value is SelectionId =>
  typeof value === "string" || (typeof value === "number" && Number.isFinite(value));

/**
 * The columns that can identify the rows of a view: `building_id` and
 * `osm_id` when the rows have them (a building's parts share its
 * `building_id`), then every other column in which each row holds a text or
 * a number and no two rows hold the same one. None, for rows that have no such
 * column.
 */
export function idColumns(rows: SelectionRows, columns: readonly string[]): string[] {
  const usable = columns.filter((c) => typeof c === "string" && c !== "" && !VIEW_COLUMNS.has(c));
  const stable = STABLE_ID_COLUMNS.filter((c) => usable.includes(c));
  if (rows.count === 0) return [...stable];
  const keys = usable.filter((column) => {
    if ((STABLE_ID_COLUMNS as readonly string[]).includes(column)) return false;
    const seen = new Set<string>();
    for (let i = 0; i < rows.count; i++) {
      const value = rows.value(i, column);
      if (!isId(value)) return false;
      const key = `${typeof value}:${value}`;
      if (seen.has(key)) return false;
      seen.add(key);
    }
    return true;
  });
  return [...stable, ...keys];
}

/**
 * The ids of the rows a view's selection picks: the values of *column* in the
 * rows its latest select covers (as a Data Pool reads it, `matchSelections`),
 * each once, in row order. A row with no value in the column has no id and is
 * left out. More than SELECTION_ID_CAP comes back as a count.
 */
export function selectedIds(
  details: Record<string, SelectDetail> | null | undefined,
  rows: SelectionRows,
  column: string,
): SelectionState {
  const picked = details ? matchSelections([{ details, priority: 1 }], rows) : [];
  const ids: SelectionId[] = [];
  const seen = new Set<string>();
  for (const index of [...new Set(picked)].sort((a, b) => a - b)) {
    const value = rows.value(index, column);
    if (!isId(value)) continue;
    const key = `${typeof value}:${value}`;
    if (seen.has(key)) continue;
    seen.add(key);
    ids.push(value);
  }
  return ids.length > SELECTION_ID_CAP ? { count: ids.length } : { ids };
}

/** The tags among *nodes* (each node's `data.selections`) that read the view *viewId*. */
export function tagsOnView(nodes: readonly { data?: any }[], viewId: string): SelectionTag[] {
  return nodes.flatMap((node) => normalizeSelections(node.data?.selections).filter((tag) => tag.node === viewId));
}

/**
 * Positions of the rows that hold, in a tag's column, one of the ids the tag
 * holds, for any of *tags*: in row order, each once. These are the rows a view
 * selects again when it is drawn again (#884). An id matches a value of its own
 * type, as `selectedIds` reads it.
 */
export function rowsHeldBy(tags: readonly SelectionTag[], rows: SelectionRows): number[] {
  const wanted = tags
    .filter((tag) => Array.isArray(tag.ids) && tag.ids.length > 0)
    .map((tag) => ({ column: tag.column, keys: new Set(tag.ids!.map((id) => `${typeof id}:${id}`)) }));
  if (wanted.length === 0) return [];
  const picked: number[] = [];
  for (let i = 0; i < rows.count; i++) {
    const holds = wanted.some(({ column, keys }) => {
      const value = rows.value(i, column);
      return isId(value) && keys.has(`${typeof value}:${value}`);
    });
    if (holds) picked.push(i);
  }
  return picked;
}

/** *tag* holding *state* in place of what it held. Emptied, it names no tab. */
export function withState(tag: SelectionTag, state: SelectionState): SelectionTag {
  const { ids: _ids, count: _count, ...rest } = tag;
  if (!("ids" in state)) return { ...rest, count: state.count };
  if (state.ids.length > 0) return { ...rest, ids: state.ids };
  const { tab: _tab, ...unnamed } = rest;
  return { ...unnamed, ids: state.ids };
}

/** *tag* as the tab *tab* wrote it: naming that tab, or none when the tab has
 * no id in a room, and none when the tag is empty. */
export function writtenBy(tag: SelectionTag, tab: number | null): SelectionTag {
  const { tab: _tab, ...rest } = tag;
  return tab === null || (Array.isArray(tag.ids) && tag.ids.length === 0) ? rest : { ...rest, tab };
}

/** Whether two tags hold the same ids, in whatever order (or the same count in their place). */
export function sameState(a: SelectionTag, b: SelectionTag): boolean {
  if (Array.isArray(a.ids) !== Array.isArray(b.ids)) return false;
  if (!Array.isArray(a.ids) || !Array.isArray(b.ids)) return a.count === b.count;
  const held = new Set(a.ids);
  return a.ids.length === b.ids.length && b.ids.every((id) => held.has(id));
}

/** Whether *details* hold a selection the user just made: a select at
 * priority 1. A view that only declared its selects, as a Vega chart does when
 * it compiles, holds none, and changes no tag. */
export function isNewSelection(details: unknown): boolean {
  return newestSelectOf(details) !== undefined;
}

/** Whether any select of *details* holds a selection. */
export function holdsSelection(details: unknown): boolean {
  if (!details || typeof details !== "object") return false;
  return Object.values(details as Record<string, SelectDetail>).some((select) => isActiveSelect(select));
}

/**
 * Whether *details*, reported after *previous*, change what the view's tags
 * hold: a new selection, or one that clears a selection *previous* held. An
 * empty one after an empty one clears nothing by itself: a view drawn again puts
 * back the selection its tags hold, or empties them (#884, `hook/useVega` and
 * `useSelectionTags`'s `clearViewTags`).
 */
export function changesSelection(previous: unknown, details: unknown): boolean {
  return isNewSelection(details) && (holdsSelection(details) || holdsSelection(previous));
}

/**
 * The layer an Autark pick names, when the selection names one: that of its
 * newest select, one view's of a node of several (utils/autkSelects).
 */
export function selectionLayer(details: unknown): string | undefined {
  return autkSelectionLayer(details);
}

/** A tag name for the view labelled *label*, unlike the names in *taken*. */
export function suggestTagName(label: string | null | undefined, taken: readonly string[]): string {
  const base = (label ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .replace(/^(\d)/, "_$1")
    .slice(0, 48) || "selection";
  if (!taken.includes(base)) return base;
  let n = 2;
  while (taken.includes(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
}
