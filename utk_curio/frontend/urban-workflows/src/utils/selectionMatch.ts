/**
 * Which rows a selection picks out.
 *
 * The Data Pool has always done this for the charts linked through it; a chart
 * joined to another by a direct interaction edge does the same thing with its
 * own rows. One implementation, so the two routes cannot disagree about what a
 * brush covers.
 *
 * A point selection names row positions: it lines up only when both ends read
 * the same rows in the same order. An interval names column values, so it
 * matches any rows that have those columns. So does a point selection over
 * fields (#847), a Vega-Lite select over `fields` or an Autark view that names
 * `selectFields`: it names the values of each point it picked, `{unit_id: 103}`,
 * and picks every row that holds them, wherever the row sits.
 */
import { ResolutionType, VisInteractionType } from "../constants";

/** One select of one source: a Vega param, or Autark's `autk_selection`. */
export interface SelectDetail {
  type: VisInteractionType | string;
  data: any;
  priority?: number;
  /** How many a point selection picks when it holds none of them, being too many to name. */
  count?: number;
}

/** One source's selection as the flow provider delivers it. */
export interface IncomingSelection {
  details: Record<string, SelectDetail>;
  priority: number;
}

/** The rows a selection is matched against. */
export interface SelectionRows {
  count: number;
  value(index: number, column: string): unknown;
}

/** A table's rows, and the columns the first of them has. */
export interface TableRows extends SelectionRows {
  columns: string[];
}

type Resolved = { priority: number | undefined; indices: number[]; active?: boolean };

const KNOWN_TYPES = new Set<string>([
  VisInteractionType.POINT,
  VisInteractionType.INTERVAL,
  VisInteractionType.UNDETERMINED,
]);

/**
 * Does this select hold a selection? A point selection names rows, or says
 * how many it picks when they are too many to name; an interval names at least
 * one column. A select that has not been used, or was cleared, holds none.
 */
export function isActiveSelect(detail: SelectDetail | undefined): boolean {
  if (!detail) return false;
  if (detail.type === VisInteractionType.POINT) return (detail.data?.length ?? 0) > 0 || (detail.count ?? 0) > 0;
  if (detail.type === VisInteractionType.INTERVAL) return Object.keys(detail.data ?? {}).length > 0;
  return false;
}

/** The entries MERGE_AND intersects: only those holding a selection. */
function forMode(entries: Resolved[], mode: string): Resolved[] {
  return mode === ResolutionType.MERGE_AND ? entries.filter((entry) => entry.active !== false) : entries;
}

/** Whether what `resolveIndices(entries, mode)` returns came from a selection. */
function resolvedActive(entries: Resolved[], mode: string): boolean {
  if (mode === ResolutionType.OVERWRITE) {
    let chosen: Resolved | undefined;
    for (const entry of entries) if (entry.priority === 1) chosen = entry;
    return chosen !== undefined && chosen.active !== false;
  }
  return entries.some((entry) => entry.active !== false);
}

/**
 * One point a point selection over fields picked: the value it holds for each
 * of its fields, `{unit_id: 103}`. A binned field's value is its bin, as vega
 * reports it: [start, end).
 */
export type PointValue = Record<string, unknown>;

const isPointValue = (entry: unknown): entry is PointValue =>
  entry != null && typeof entry === "object" && !Array.isArray(entry);

const comparable = (value: unknown) => (value instanceof Date ? value.getTime() : value);

const isBin = (held: unknown): held is unknown[] => Array.isArray(held) && held.length === 2;

/**
 * Whether no row can hold *held*: undefined, which would otherwise be held by
 * every row that lacks the field, and NaN (an invalid Date too), which equals
 * nothing.
 */
const holdsNothing = (held: unknown) => {
  const value = comparable(held);
  return value === undefined || (typeof value === "number" && Number.isNaN(value));
};

/** Whether a row's *value* is the one a point *held*: equal, or inside the [start, end) of a bin. */
function holdsValue(held: unknown, value: unknown): boolean {
  if (isBin(held)) {
    const [start, end, at] = [comparable(held[0]), comparable(held[1]), comparable(value)];
    return typeof at === "number" && typeof start === "number" && typeof end === "number"
      && start <= at && at < end;
  }
  return comparable(held) === comparable(value);
}

/** Values to the values of the next field, down to an empty map: one tree per set of fields. */
type ValueTree = Map<unknown, ValueTree>;

/**
 * Positions of the rows that hold every field value of one of *points*, in row
 * order.
 *
 * A brush over thousands of rows sends thousands of points, so exact values
 * are looked up rather than compared with every row: the points that name the
 * same fields share a tree of their values, keyed as `comparable` gives them.
 * A Map compares its keys as `===` does but for NaN, which no point holds
 * here. A point with a bin is compared with each row. Each row's value of a
 * field is read once.
 */
function rowsHolding(points: PointValue[], rows: SelectionRows): number[] {
  const trees = new Map<string, { fields: string[]; tree: ValueTree }>();
  const binned: Array<Array<[string, unknown]>> = [];
  for (const point of points) {
    const held = Object.entries(point);
    if (held.length === 0 || held.some(([, value]) => holdsNothing(value))) continue;
    if (held.some(([, value]) => isBin(value))) {
      binned.push(held);
      continue;
    }
    held.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    const fields = held.map(([field]) => field);
    const key = JSON.stringify(fields);
    if (!trees.has(key)) trees.set(key, { fields, tree: new Map() });
    let level = trees.get(key)!.tree;
    for (const [, value] of held) {
      const at = comparable(value);
      if (!level.has(at)) level.set(at, new Map());
      level = level.get(at)!;
    }
  }

  const indices: number[] = [];
  for (let i = 0; i < rows.count; i++) {
    const read = new Map<string, unknown>();
    const valueOf = (field: string) => {
      if (!read.has(field)) read.set(field, rows.value(i, field));
      return read.get(field);
    };
    let holds = false;
    for (const { fields, tree } of trees.values()) {
      let level: ValueTree | undefined = tree;
      for (const field of fields) {
        level = level.get(comparable(valueOf(field)));
        if (!level) break;
      }
      if (level) {
        holds = true;
        break;
      }
    }
    if (!holds) holds = binned.some((held) => held.every(([field, value]) => holdsValue(value, valueOf(field))));
    if (holds) indices.push(i);
  }
  return indices;
}

/** Text that starts as an ISO date, as a table holds dates: "2020-01-02", "2020-01-02T10:00:00". */
const ISO_DATE = /^\d{4}-\d{2}-\d{2}/;

/**
 * A row's value as a numeric range reads it: a number, a Date's time, text
 * that reads as a number, or the time of text that starts as an ISO date (a
 * temporal brush's bounds are times). Anything else (a column the row lacks, a
 * null, other text) is NaN, which no range holds (#872).
 */
function rangeValue(value: unknown): number {
  const at = comparable(value);
  if (typeof at === "number") return at;
  if (typeof at !== "string" || at.trim() === "") return NaN;
  const number = Number(at);
  if (Number.isFinite(number) || !ISO_DATE.test(at)) return number;
  // Vega's parse of the same text: a date alone is UTC, a time without a zone is local.
  return Date.parse(at);
}

/** Row positions one select covers. */
export function selectIndices(detail: SelectDetail, rows: SelectionRows): number[] {
  if (detail.type === VisInteractionType.POINT) {
    const data: unknown[] = detail.data ?? [];
    // A point over fields names values; any other point, row positions.
    if (data.some(isPointValue)) return rowsHolding(data.filter(isPointValue), rows);
    return data.map((index) => index as number);
  }
  if (detail.type !== VisInteractionType.INTERVAL) return [];

  const brushedColumns = Object.keys(detail.data ?? {});
  const indices: number[] = [];
  if (brushedColumns.length === 0) return indices;

  for (let i = 0; i < rows.count; i++) {
    let interacted = true;
    for (const column of brushedColumns) {
      const bounds = detail.data[column];
      if (bounds.length > 0 && typeof bounds[0] === "string") {
        // categorical or ordinal
        if (!bounds.includes(rows.value(i, column))) {
          interacted = false;
          break;
        }
      } else if (bounds.length === 2) {
        // numerical interval: a row with no number in the column is outside it
        const value = rangeValue(rows.value(i, column));
        if (!Number.isFinite(value) || value < bounds[0] || value > bounds[1]) {
          interacted = false;
          break;
        }
      }
    }
    if (interacted) indices.push(i);
  }
  return indices;
}

/** OVERWRITE keeps the latest (priority 1) entry; MERGE_AND intersects; MERGE_OR unions. */
export function resolveIndices(entries: Resolved[], mode: string): number[] {
  if (mode === ResolutionType.OVERWRITE) {
    let chosen: number[] = [];
    for (const entry of entries) {
      if (entry.priority === 1) chosen = [...entry.indices];
    }
    return chosen;
  }
  if (mode === ResolutionType.MERGE_AND) {
    const all = entries.map((entry) => [...entry.indices]);
    if (all.length === 0) return [];
    return all.reduce((a, b) => a.filter((c) => b.includes(c)));
  }
  if (mode === ResolutionType.MERGE_OR) {
    const union = new Set<number>();
    for (const entry of entries) for (const index of entry.indices) union.add(index);
    return Array.from(union);
  }
  return [];
}

/**
 * The row positions a set of incoming selections picks out: each source's
 * selects are resolved by `plot`, then the sources by `between`.
 *
 * MERGE_AND intersects the selections that are active: a select nobody has
 * used, or one that was cleared, takes no part, so one chart's brush still
 * shows while the other charts have nothing selected. A selection that is
 * active and covers no row does take part, and leaves nothing.
 */
export function matchSelections(
  selections: IncomingSelection[],
  rows: SelectionRows,
  modes: { plot?: string; between?: string } = {},
): number[] {
  const plot = modes.plot ?? ResolutionType.OVERWRITE;
  const between = modes.between ?? ResolutionType.OVERWRITE;
  const perSource: Resolved[] = [];
  for (const selection of selections) {
    const details = selection?.details ?? {};
    const perSelect: Resolved[] = Object.keys(details)
      .filter((select) => KNOWN_TYPES.has(details[select]?.type))
      .map((select) => ({
        priority: details[select].priority,
        indices: selectIndices(details[select], rows),
        active: isActiveSelect(details[select]),
      }));
    perSource.push({
      priority: selection?.priority,
      indices: resolveIndices(forMode(perSelect, plot), plot),
      active: resolvedActive(perSelect, plot),
    });
  }
  return resolveIndices(forMode(perSource, between), between);
}

/** Rows of a column-major frame, `{col: [...]}` or `{col: {"0": ...}}`. */
export function columnRows(data: Record<string, any>): TableRows {
  const columns = Object.keys(data ?? {});
  const keys = columns.length > 0 ? Object.keys(data[columns[0]] ?? {}) : [];
  return {
    count: keys.length,
    columns,
    value: (index, column) => data[column]?.[keys[index]],
  };
}

/** Rows of a FeatureCollection: each feature's properties. */
export function featureRows(fc: { features?: any[] } | null | undefined): TableRows {
  const features = fc?.features ?? [];
  return {
    count: features.length,
    columns: Object.keys(features[0]?.properties ?? {}),
    value: (index, column) => features[index]?.properties?.[column],
  };
}

/** Rows that are already objects, as a Vega view holds them. */
export function objectRows(rows: any[]): TableRows {
  return {
    count: rows.length,
    columns: Object.keys(rows[0] ?? {}),
    value: (index, column) => rows[index]?.[column],
  };
}

/** Columns a view adds to its own rows, which identify none of them elsewhere. */
export const VIEW_COLUMNS: ReadonlySet<string> = new Set(["__row_index__", "__input__", "_vgsid_", "interacted", "linked"]);

/** Whether *value* can tell a row from another: a text, a number or a truth value. */
const tellsRows = (value: unknown) => typeof value === "string" || typeof value === "boolean" || Number.isFinite(value);

/**
 * Whether two tables hold the same rows in the same order, as a table made from
 * another by adding or changing columns does: as many rows, with the same ids (a
 * column both have, which holds another value in every row) or, in tables with no
 * such column, the same values in every column both have, one of which varies.
 */
export function sameRows(one: TableRows, other: TableRows): boolean {
  if (one.count !== other.count) return false;
  const shared = one.columns.filter((column) => !VIEW_COLUMNS.has(column) && other.columns.includes(column));
  let differ = false;
  let varies = false;
  for (const column of shared) {
    const held = new Set<unknown>();
    let alike = true;
    for (let index = 0; alike && index < one.count; index++) {
      const here = one.value(index, column);
      const there = other.value(index, column);
      if (typeof here !== typeof there || !tellsRows(here) || !tellsRows(there)) continue;
      alike = here === there;
      held.add(here);
    }
    if (alike && held.size === one.count) return true;
    differ ||= !alike;
    varies ||= alike && held.size > 1;
  }
  return varies && !differ;
}
