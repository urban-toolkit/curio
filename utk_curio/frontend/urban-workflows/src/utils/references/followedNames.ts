/**
 * The names a dataflow's texts call tables by, once its connections change.
 *
 * A chart's or a map's document, a Map Editor's edit and a Data Export's part
 * call a table with no name of its own by its number, `input_1`: its place
 * among the node's inputs, or among the tabs of a Data Pool or the inputs of a
 * view above it. So a connection that goes moves the numbers of the tables
 * after it, in every node below too, through further pools and views, the Map
 * Editors that hand their input on and the Autark steps that compute on it.
 * Each text is to follow its table, and a name whose table went is to say so
 * (`input_?`) wherever it would read another.
 *
 * So each table is told by where it comes from: the connections down to the
 * node, then its place in the output its source made. What a node reads before
 * and after the change says whose each name is, and what its table is called
 * then. An output nobody has read may hold any number of tables, one at least:
 * a name that may be one of those keeps up with them while they all move alike,
 * and is `input_?` otherwise.
 *
 * Pure, with no registry and no flow: the canvas asks it for a connection
 * somebody deletes (providers/flow/followedOnCanvas), and the server for one an
 * agent or a program takes out, in Node (adapters/node/autkDataCompileServer,
 * which utk_curio/common/autk_data_compiler.py runs).
 */
import { inputTableName, nameOnCircle } from "../../contracts/autkGrammar";
import { autkOnlyDrawsItsInputString } from "../autkSpecKind";
import { editsOnRenamedLayers, readEditFeaturesCode } from "../editFeatures/editFeatures";
import { VEGA_LITE, inputName } from "./codeReferences";
import { AUTK_GRAMMAR, BY_NUMBER_RE, TYPED_RE, renameTypedInputs } from "./typedInputs";

/** What a node makes of its input, as far as names go: a Data Pool numbers its
 * tables; a view (a Simple View) and a chart hand it on as it came, and so
 * does an Autark node that only draws it; a Map Editor hands it on with its
 * edits. None for a node whose output is its own, whatever it reads. */
export type NamingKind = "pool" | "view" | "chart" | "autark" | "editor" | "export";

export interface NamingNode {
  id: string;
  kind?: NamingKind | null;
  code?: string;
  widgets?: unknown;
}

/** A data connection, into circle *slot* of its target. */
export interface NamingEdge {
  id: string;
  source: string;
  target: string;
  slot: number;
}

export interface NamingGraph {
  nodes: readonly NamingNode[];
  edges: readonly NamingEdge[];
}

/** A plain table in a Python list, which has no name until a Data Pool makes a tab of it. */
export const IN_A_LIST = 0;
/** One thing an output holds: a table by its own name, null for one with none,
 * or `IN_A_LIST`; and a value, which no name is of, as whether a Data Pool
 * makes a tab of it (not of one in a list). */
export type Held = string | null | typeof IN_A_LIST | boolean;
/** What an output holds, in order; null for one nobody has read. */
export type Tables = ReadonlyArray<Held> | null;

/** What of a node changed as its names followed. */
export interface FollowedText {
  code?: string;
  widgets?: unknown;
}

/** A table a node reads. */
interface Row {
  /** Where it comes from: the connections down to the node, the last first, then its place in its source's output. */
  from: string;
  /** Its number. */
  index: number;
  /** Its own name. */
  name: string | null;
  /** The names it came with, the one its source gave it last, where that is another circle's number (`byTheirCircles` in utils/autkInput). */
  came?: string[];
  /** It takes a number and no name: a value, or, until it is a pool's tab, a plain table in a list. */
  nameless?: "value" | "listed";
  /** It stands for all the tables of an output nobody has read. */
  open?: true;
  /** A Map Editor made it. */
  made?: true;
}

interface Reads {
  rows: Row[];
  /** Whether each table has a number of its own, as a pool's tabs and the parts
   * of one output have, or all that one input brings have that input's. */
  runs: boolean;
  /** One of its several inputs brings other than one table. A Map Editor hands
   * those on in the shape they came, which only the map it feeds still counts so. */
  nested?: boolean;
}

/** What a node reads before the change and after it. */
type Pair = [was: Reads, now: Reads];

const NOTHING: Reads = { rows: [], runs: true };
/** What an output nobody has read brings. */
const UNREAD: Row[] = [{ from: "", index: 0, name: null, open: true }];
/** The numbers an output nobody has read takes up: more than anybody types, so no table after it has a number to be called by. */
const MANY = 1_000_000;

const same = ([was, now]: Pair): boolean => JSON.stringify(was) === JSON.stringify(now);

/** *rows* with a number each, one after another. */
function numbered(rows: readonly Row[]): Row[] {
  let next = 0;
  return rows.map((row) => {
    const index = next;
    next += row.open ? MANY : 1;
    return { ...row, index };
  });
}

/** Whether *row* is all that its number brings among *rows*, but for what a Map Editor made there. */
function isAlone(row: Row, rows: readonly Row[]): boolean {
  const brought = rows.filter(({ index, nameless }) => index === row.index && !nameless);
  const came = brought.length === 1 ? brought : brought.filter(({ made }) => !made);
  return came.length === 1 && came[0] === row;
}

/** *rows*, what each of a node's *circles* circles brings a map, with each number left to its circle, as the map reads them (`byTheirCircles` in utils/autkInput). */
function byTheirCircles(rows: readonly Row[], circles: number): Row[] {
  return rows.map((row) => {
    const name = row.name && nameOnCircle(row.name, row.index, circles);
    if (!name || name === row.name) return row;
    const alone = isAlone(row, rows);
    return { ...row, name: alone ? null : name, came: alone ? [name, row.name!] : [row.name!] };
  });
}

/** *reads*, each table under the name it came with, as a node that hands its input on as it came does. */
const asItCame = (reads: Reads): Reads => ({
  ...reads, rows: reads.rows.map(({ came, ...row }) => (came ? { ...row, name: came[came.length - 1] } : row)),
});

/**
 * The names a node calls *rows* by, each with its table, as a map gives them
 * (`namedFrames` and `namesOf` in utils/autkInput): a table's own name; else
 * its number, `input_1`, and `input_1_1` for the next one of that number; the
 * number too of a named one that is all its input brings; and those it came
 * with that no other table has.
 */
function calledBy(rows: readonly Row[]): Map<string, Row> {
  const names = new Map<string, Row>();
  const opened = new Set<number>();
  for (const row of rows) {
    if (row.nameless) continue;
    if (row.open) opened.add(row.index);
    else if (row.name !== null) {
      if (!names.has(row.name)) names.set(row.name, row);
    } else if (!opened.has(row.index) && row.index < MANY) {
      const first = inputTableName(row.index);
      let name = first;
      for (let n = 1; names.has(name); n += 1) name = `${first}_${n}`;
      names.set(name, row);
    }
  }
  for (const row of rows) {
    const name = inputTableName(row.index);
    if (isAlone(row, rows) && !row.open && row.index < MANY && !names.has(name)) names.set(name, row);
  }
  for (const row of rows) for (const name of row.came ?? []) if (!names.has(name)) names.set(name, row);
  return names;
}

/** *rows*, but those of an output nobody has read, each with a name of its own: the one the node calls it by. */
function named(rows: readonly Row[]): Row[] {
  const names = calledBy(rows);
  const nameOf = (row: Row) => row.name ?? [...names].find(([, { from }]) => from === row.from)?.[0] ?? null;
  return rows.map(({ came: _came, ...row }) => (row.open ? row : { ...row, name: nameOf(row) }));
}

/** How many inputs *node*, fed by *wired* connections, counts: a Map Editor's call lists each of its circles, one an agent left empty too. */
function inputsOf(node: NamingNode | undefined, wired: number): number {
  const read = node?.kind === "editor" ? readEditFeaturesCode(node.code) : null;
  return (read && "circles" in read ? read.circles : undefined) ?? wired;
}

/** What each node reads before the change and after it. */
function readsOf(before: NamingGraph, after: NamingGraph, tablesOf: (edge: NamingEdge) => Tables): (id: string) => Pair {
  const sides = [before, after].map(({ nodes, edges }) => ({ nodes: new Map(nodes.map((node) => [node.id, node])), edges }));
  const wiredInto = (side: 0 | 1, id: string) => sides[side].edges.filter(({ target }) => target === id).sort((one, other) => one.slot - other.slot);
  const [had, kept] = sides.map(({ edges }) => new Set(edges.map(({ id }) => id)));
  const known = new Map<string, Pair>();

  /** What *edge*'s source made, by itself. */
  const made = (edge: NamingEdge): Reads => {
    const rows = tablesOf(edge)?.flatMap((held, index): Row[] => {
      if (held === false) return [];
      const nameless = held === true ? "value" : held === IN_A_LIST ? "listed" : undefined;
      return [{ from: String(index), index, name: typeof held === "string" ? held : null, ...(nameless ? { nameless } : {}) }];
    });
    return { rows: rows ?? UNREAD, runs: true };
  };

  /** What *edge*'s source hands *reader*. */
  const handedOn = (side: 0 | 1, edge: NamingEdge, reader: NamingNode | undefined): Reads => {
    const source = sides[side].nodes.get(edge.source);
    const { kind, code = "" } = source ?? {};
    if (kind === "pool" || kind === "view" || kind === "chart" || (kind === "autark" && autkOnlyDrawsItsInputString(code))) {
      return asItCame(into(edge.source)[side]);
    }
    if (kind !== "autark" && kind !== "editor") return made(edge);
    const pair = into(edge.source);
    const { rows, runs, nested } = pair[side];
    const read = kind === "editor" ? readEditFeaturesCode(code) : null;
    if (read && !("problem" in read) && (reader?.kind === "autark" || !nested)) {
      // Once several tables would have one number, each goes on under its name there.
      const each = !runs && (nested || inputsOf(source, wiredInto(side, edge.source).length) > 1);
      const layers = (read.settings?.newLayers ?? []).map(({ name }): Row => ({ from: `new ${name}`, index: 0, name, made: true }));
      return { rows: numbered([...(each ? named(rows) : rows), ...layers]), runs: true };
    }
    // Its output, while nothing above it changed. Of its next one no more is known
    // than that an Autark step hands each table on under the name it has there.
    if (same(pair)) return made(edge);
    const next: Row = { from: `made ${side}`, index: 0, name: null, open: true };
    return { rows: numbered(kind === "autark" ? [next, ...named(rows)] : [next]), runs: true };
  };

  /**
   * What *edge* brings *reader*. One drawn on the circle another left stands in
   * for it: the names there are the new input's. And of a pool or a view left
   * with no input before, whose own connection goes now, nobody knows how many
   * tables the names below still count.
   */
  const brought = (side: 0 | 1, edge: NamingEdge, reader: NamingNode | undefined): Reads => {
    const left = side === 1 && !had.has(edge.id)
      ? before.edges.find(({ id, target, slot }) => !kept.has(id) && target === edge.target && slot === edge.slot) : undefined;
    const given = left ? handedOn(0, left, reader) : handedOn(side, edge, reader);
    const rows = given.rows.length === 0 && !kept.has(edge.id) ? UNREAD : given.rows;
    return { ...given, rows: rows.map((row) => ({ ...row, from: `${(left ?? edge).id}/${row.from}` })) };
  };

  const readsAt = (side: 0 | 1, id: string): Reads | null => {
    const node = sides[side].nodes.get(id);
    const circles = wiredInto(side, id);
    if (circles.length === 0) return null;
    const each = circles.map((edge) => brought(side, edge, node));
    const nested = each.length > 1 ? each.some(({ rows }) => rows.length !== 1 || rows[0].open) : each[0].nested;
    if (node?.kind === "pool") {
      const tabs = each.flatMap(({ rows }) => rows).map(({ nameless, ...row }): Row => (nameless === "value" ? { ...row, nameless } : row));
      return { rows: numbered(tabs), runs: true, nested };
    }
    if (inputsOf(node, circles.length) < 2) return each[0];
    const numberOf = (at: number) => (node?.kind === "editor" ? circles[at].slot : at);
    const rows = each.flatMap((one, at) => one.rows.map((row) => ({ ...row, index: numberOf(at) })));
    const drawn = node?.kind === "autark" || node?.kind === "chart";
    return { rows: drawn ? byTheirCircles(rows, circles.length) : rows, runs: false, nested };
  };

  /** What the node *id* reads. One left with no input reads nothing yet: the names below it wait for its next one. */
  const into = (id: string): Pair => {
    const held = known.get(id);
    if (held) return held;
    known.set(id, [NOTHING, NOTHING]);
    const was = readsAt(0, id) ?? NOTHING;
    const pair: Pair = [was, readsAt(1, id) ?? was];
    known.set(id, pair);
    return pair;
  };
  return into;
}

/** The row of *reads*, an output nobody has read, that `input_<at>`, or one after it, may be a table of. */
const openAt = ({ rows, runs }: Reads, at: number): Row | undefined => rows.find(({ open, index }) => open && (runs ? index <= at : index === at));

/** Whether *name* is a table of *reads*, or may be. */
function namesOne(reads: Reads, name: string): boolean {
  const typed = TYPED_RE.exec(name);
  return calledBy(reads.rows).has(name) || (typed ? openAt(reads, Number(typed[1])) !== undefined : reads.rows.some(({ open }) => open));
}

/** Whether each table that is left has the number it had, and none that went shared it: what went stood after them all, and a name of it waits for the next connection. */
const onlyTheLastWent = ([was, now]: Pair): boolean => was.runs === now.runs
  && now.rows.every(({ from, index }, at) => was.rows[at]?.from === from && was.rows[at].index === index)
  && was.rows.slice(now.rows.length).every(({ index }) => now.rows.every((row) => row.index < index));

/**
 * What a name before the change is after it: the name its table has then; or
 * null when its table is gone, or nobody can say which it is, and the tables
 * after it moved, or one of them has the name now. Otherwise it stays as it is,
 * for the next connection there to be read by. One that was no table's keeps
 * its distance from those there are. An edit (*edits*) is read by a run, which
 * counts places where a map counts inputs (`_pick_layer` in
 * sandbox/util/feature_edits.py): those of an output nobody has read, once it is
 * all that is left, and `input_1_2`, when no layer has that name, as the place 2.
 */
function follower(pair: Pair, edits = false): (name: string) => string | null {
  const [was, now] = pair;
  const [before, after] = [calledBy(was.rows), calledBy(now.rows)];
  const there = new Map(now.rows.map((row) => [row.from, row]));
  const left = was.rows.filter(({ from }) => there.has(from));
  const last = left[left.length - 1];
  const written = (index: number, more = 0) => (index < MANY ? `${inputTableName(index)}${more > 0 ? `_${more}` : ""}` : null);
  // How many tables with no name come before *row* among those of its number.
  const beside = ({ rows }: Reads, row: Row) => rows.slice(0, rows.indexOf(row))
    .filter(({ index, name, nameless }) => index === row.index && name === null && !nameless).length;
  const nameNow = (name: string): string | null => {
    const typed = TYPED_RE.exec(name);
    const row = before.get(name);
    if (row) return [...after].find(([one, { from }]) => from === row.from && BY_NUMBER_RE.test(one) === BY_NUMBER_RE.test(name))?.[0] ?? null;
    if (!typed) return name;
    const [at, more] = [Number(typed[1]), Number(typed[2] ?? 0)];
    const open = openAt(was, at);
    if (!open) {
      // One more of an input that is still there, or of the connections to come after them all.
      const its = was.runs ? [] : was.rows.filter(({ index }) => index === at);
      const near = left.find((one) => its.includes(one)) ?? (last && at > last.index ? last : null);
      if (near) return written(at - near.index + there.get(near.from)!.index, more);
      return its.length > 0 ? null : name;
    }
    // Each input of a pool makes a tab at least: the table of the number *at* is of one of the first that many.
    const among = was.rows.slice(was.rows.indexOf(open), was.runs ? at + 1 : undefined).filter(({ index }) => was.runs || index === at);
    const held = there.get(open.from);
    // One of them that went, or that moved by another count than the first, may be the one *name* is of.
    if (!held || among.some(({ from, index }) => there.get(from)?.index !== held.index + index - open.index)) return null;
    if (was.runs && more > 0) return name;
    const nth = was.runs ? at - open.index : more - beside(was, open);
    // Called by its input before and by its place then, or the other way round: only the first of an output that is all there is.
    const sole = ({ rows, runs }: Reads, row: Row) => rows.every((one) => one === row || !(runs || one.index === row.index));
    if (was.runs !== now.runs && (edits || nth > 0 || !sole(was, open) || !sole(now, held))) return null;
    return now.runs ? written(held.index + nth) : written(held.index, nth + beside(now, held));
  };
  const stay = onlyTheLastWent(pair);
  return (name) => {
    const to = nameNow(name);
    if (to !== null) return to;
    const [, at, more] = TYPED_RE.exec(name) ?? [];
    // A table that is left can be called by the number of the circle that went.
    if (stay && !(edits && more) && !after.has(name)) return name;
    const row = before.get(name) ?? openAt(was, Number(at)) ?? was.rows.find(({ index }) => index >= Number(at));
    const moved = was.rows.slice(was.rows.indexOf(row!) + 1).some((one) => left.includes(one));
    return moved || namesOne(now, name) || (edits && more && left.length > 0) ? null : name;
  };
}

/**
 * The same for the layers of a Map Editor's edits. A run gives the one table
 * left, when it has no name, to an edit on any layer but a number's, and to
 * one that names no layer (`_pick_layer` in sandbox/util/feature_edits.py).
 */
function layerFollower(pair: Pair): (layer?: string) => string | null | undefined {
  const [was, now] = pair;
  const follow = follower(pair, true);
  const there = new Set(now.rows.map(({ from }) => from));
  const tables = ({ rows }: Reads) => rows.filter(({ made, nameless }) => !made && nameless !== "value");
  const came = tables(now);
  const oneLeft = came.length === 1 && tables(was).length > 1;
  const unread = was.rows.filter(({ open }) => open);
  const stay = onlyTheLastWent(pair);
  return (layer) => {
    if (layer === undefined) return oneLeft ? null : undefined;
    if (TYPED_RE.test(layer)) return follow(layer);
    const row = calledBy(was.rows).get(layer);
    // It is still there, or it is of an output nobody has read, and each of those is.
    if (row ? there.has(row.from) : unread.length > 0 && unread.every(({ from }) => there.has(from))) return layer;
    return (oneLeft && came[0].name === null) || (!stay && namesOne(now, layer)) ? null : layer;
  };
}

/** A part's label by its kind and its place, as `kindLabel` writes it (utils/dataExportParts). */
const PART_LABEL_RE = /^(.+ · part )([1-9]\d*)$/;

/** The same for *value*, a Data Export's part, which its place names, in its label or alone. Each input of a view is one part, whatever it brings. */
function followedPart(pair: Pair, value: string): string {
  const [was, now] = pair;
  const follow = follower(pair);
  if (was.rows.some(({ name }) => name === value)) return TYPED_RE.test(value) ? follow(value) ?? inputName(null) : value;
  const label = PART_LABEL_RE.exec(value);
  if (!label && !/^\d+$/.test(value.trim())) return value;
  const place = label ? Number(label[2]) - 1 : Number(value);
  const write = (index: number) => (label ? `${label[1]}${index + 1}` : String(index));
  const its = was.rows.filter(({ index, open }) => index === place && !(open && was.runs));
  if (its.length > 0) {
    const held = now.rows.find(({ from }) => its.some((row) => row.from === from));
    // All that is left is no part of several.
    if (held && now.runs && (!was.runs || now.rows.length === 1)) return "";
    if (held) return held.index < MANY ? write(held.index) : inputName(null);
    const after = was.rows.slice(was.rows.indexOf(its[its.length - 1]) + 1);
    const moved = after.some(({ from }) => now.rows.some((row) => row.from === from));
    return moved || now.rows.some(({ index, open }) => (open ? index <= place : index === place)) ? inputName(null) : value;
  }
  const typed = follow(inputTableName(place));
  return typed === null ? inputName(null) : write(Number(TYPED_RE.exec(typed)![1]));
}

/** The Part widget of a Data Export (adapters/node/dataExportBehavior). */
const PART_WIDGET = "part";

function followedParts(pair: Pair, widgets: unknown): unknown {
  if (!Array.isArray(widgets)) return widgets;
  const next = widgets.map((widget) => {
    const value = widget?.name === PART_WIDGET ? widget.value ?? widget.default : null;
    const to = typeof value === "string" && value !== "" ? followedPart(pair, value) : value;
    return to === value ? widget : { ...widget, value: to };
  });
  return next.some((widget, at) => widget !== widgets[at]) ? next : widgets;
}

/**
 * The texts of *after* whose names followed the change from *before*, by their
 * nodes: connections that went, and new ones on circles above others'.
 * *tablesOf* gives what the output an edge of either brings holds. It reads each
 * text as one the change left alone: the caller leaves out those it wrote. Of
 * *moved*, a Map Editor whose circles moved and whose call follows them
 * (`editsWithoutInputs`), only the layers with names of their own are looked at.
 */
export function followNames(
  before: NamingGraph, after: NamingGraph, tablesOf: (edge: NamingEdge) => Tables, moved?: string,
): Map<string, FollowedText> {
  const into = readsOf(before, after, tablesOf);
  const followed = new Map<string, FollowedText>();
  for (const { id, kind, code = "", widgets } of after.nodes) {
    if (kind !== "chart" && kind !== "autark" && kind !== "editor" && kind !== "export") continue;
    const pair = into(id);
    if (same(pair)) continue;
    if (kind === "export") {
      const next = followedParts(pair, widgets);
      if (next !== widgets) followed.set(id, { widgets: next });
      continue;
    }
    const layers = layerFollower(pair);
    const next = kind === "editor"
      ? editsOnRenamedLayers(code, id === moved ? (layer) => (layer === undefined || TYPED_RE.test(layer) ? layer : layers(layer)) : layers)
      : renameTypedInputs(code, kind === "chart" ? VEGA_LITE : AUTK_GRAMMAR, follower(pair));
    if (next !== code) followed.set(id, { code: next });
  }
  return followed;
}
