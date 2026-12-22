// An agent's selection in a view (the View Analyst's `view.select`): the
// dataflow holds one entry per view of a node (`metadata.sharedSelections`,
// `node.data.sharedSelections` on the canvas), and every tab puts it into its
// own view over the rows that view holds, as clicks on those rows would,
// marked as the agent's. What each view shows of it is told here, for the
// badge under the node, which also asks a view to show it again.
import { autkSelectionKey } from "../autkSelects";
import type { SelectionRows } from "../selectionMatch";
import { rowsHeldBy, type SelectionId } from "./selectionTags";

/** The key of a node's one view: a Vega-Lite chart, or an Autark node of one view. */
export const NODE_VIEW = "*";

/** One agent's selection in one view, as the dataflow holds it. */
export interface AgentSelectionEntry {
  /** The view's key field, whose values name the rows. */
  field: string;
  values: SelectionId[];
  /** The Autark layer the values are on, when the view names one. */
  layer?: string;
  /** The agent's name, "View Analyst". */
  agent?: string;
  coord?: string;
  attachmentId?: string;
  /** The change that made the selection, whose Undo takes it off. */
  changeId: string;
  /** Who asked the agent for it. */
  asker?: { account?: string; name?: string };
  /** When it was made, an ISO time. */
  at?: string;
}

const isText = (value: unknown): value is string => typeof value === "string" && value.length > 0;
const isValue = (value: unknown): value is SelectionId =>
  typeof value === "string" || (typeof value === "number" && Number.isFinite(value));

/** The entry *raw* is, when it is one: a field, its values and the change that made it. */
function entryOf(raw: unknown): AgentSelectionEntry | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const held = raw as Record<string, unknown>;
  if (!isText(held.field) || !isText(held.changeId) || !Array.isArray(held.values)) return null;
  const entry: AgentSelectionEntry = { field: held.field, values: held.values.filter(isValue), changeId: held.changeId };
  for (const name of ["layer", "agent", "coord", "attachmentId", "at"] as const) {
    if (isText(held[name])) entry[name] = held[name] as string;
  }
  const asker = held.asker;
  if (asker && typeof asker === "object" && !Array.isArray(asker)) {
    const { account, name } = asker as Record<string, unknown>;
    entry.asker = { ...(isText(account) ? { account } : {}), ...(isText(name) ? { name } : {}) };
  }
  return entry;
}

/** The entries a node's `sharedSelections` holds, by view; anything that is no entry is left out. */
export function agentSelectionEntries(sharedSelections: unknown): Record<string, AgentSelectionEntry> {
  if (!sharedSelections || typeof sharedSelections !== "object" || Array.isArray(sharedSelections)) return {};
  const found: Record<string, AgentSelectionEntry> = {};
  for (const [view, raw] of Object.entries(sharedSelections as Record<string, unknown>)) {
    const entry = entryOf(raw);
    if (entry) found[view] = entry;
  }
  return found;
}

/** The entry a node's `sharedSelections` holds for its view *view*, or null. */
export function agentSelectionOf(sharedSelections: unknown, view: string = NODE_VIEW): AgentSelectionEntry | null {
  return agentSelectionEntries(sharedSelections)[view] ?? null;
}

/** A node's `sharedSelections` without its view *view*'s entry: what a Clear writes. */
export function withoutAgentSelection(sharedSelections: unknown, view: string): Record<string, unknown> {
  if (!sharedSelections || typeof sharedSelections !== "object" || Array.isArray(sharedSelections)) return {};
  const { [view]: _cleared, ...rest } = sharedSelections as Record<string, unknown>;
  return rest;
}

/**
 * The mark a view's select carries when the view put an agent's selection in
 * it: the change whose selection it shows, or null when the view went back to
 * the selection it showed before, the agent's taken off. A person's own
 * selection carries none. A marked selection writes no selection tag, but in
 * the tab that asked for it, once (`useSelectionTags`), and is no selection
 * of the person's that a message tells an agent (`liveSelections`).
 */
export const AGENT_CHANGE = "agentChange";

/** The select of *details* a reader takes as the newest: the one at priority 1. */
function newestSelect(details: unknown): Record<string, unknown> | undefined {
  if (!details || typeof details !== "object") return undefined;
  return Object.values(details as Record<string, any>).find((select) => select?.priority === 1);
}

/** Whether a view's newest select in *details* is one it put in or took off for an agent. */
export function isAgentReport(details: unknown): boolean {
  const select = newestSelect(details);
  return select !== undefined && AGENT_CHANGE in select && select[AGENT_CHANGE] !== undefined;
}

/** The change whose selection *select* holds, when it holds an agent's. */
export function agentChangeOfSelect(select: unknown): string | null {
  const mark = select && typeof select === "object" ? (select as Record<string, unknown>)[AGENT_CHANGE] : undefined;
  return isText(mark) ? mark : null;
}

/**
 * The change whose selection the selection *details* a node reported show in
 * its view *view*: its newest select's for the node's one view, else the
 * select of that Autark view. Null when they show none.
 */
export function agentChangeShown(details: unknown, view: string): string | null {
  if (!details || typeof details !== "object") return null;
  if (view === NODE_VIEW) return agentChangeOfSelect(newestSelect(details));
  return agentChangeOfSelect((details as Record<string, unknown>)[autkSelectionKey(view)]);
}

/** Positions among *rows* of the rows holding one of *entry*'s values in its field. */
export function rowsOfAgentSelection(entry: AgentSelectionEntry, rows: SelectionRows): number[] {
  return rowsHeldBy([{ name: "", node: "", column: entry.field, ids: entry.values }], rows);
}

/** How many of *entry*'s values the rows at *picked* among *rows* hold, each value once. */
export function valuesHere(entry: AgentSelectionEntry, rows: SelectionRows, picked: readonly number[]): number {
  const seen = new Set<string>();
  for (const index of picked) {
    const value = rows.value(index, entry.field);
    if (isValue(value)) seen.add(`${typeof value}:${value}`);
  }
  return seen.size;
}

/** What a selection of *count* rows on *field* holds, in words: "buildings" for `building_id`, else rows. */
export function selectionNoun(field: string, count: number): string {
  const stem = /^([a-z]{4,})_id$/i.exec(field)?.[1]?.toLowerCase();
  if (!stem) return count === 1 ? "row" : "rows";
  if (count === 1) return stem;
  if (/[^aeiou]y$/.test(stem)) return `${stem.slice(0, -1)}ies`;
  if (/(s|x|z|ch|sh)$/.test(stem)) return `${stem}es`;
  return `${stem}s`;
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** When *at* was, after "asked": nothing today, " on Tuesday" this week, else " on Dec 12". */
export function askedWhen(at: string | undefined, now: Date = new Date()): string {
  if (!at) return "";
  const when = new Date(at);
  if (Number.isNaN(when.getTime())) return "";
  const day = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const daysAgo = Math.round((day(now) - day(when)) / DAY_MS);
  if (daysAgo <= 0) return "";
  if (daysAgo < 7) return ` on ${when.toLocaleDateString("en-US", { weekday: "long" })}`;
  return ` on ${when.toLocaleDateString("en-US", { month: "short", day: "numeric" })}`;
}

/** The agent's name an entry gives, else the last part of its coord's, "View Analyst". */
export function agentNameOf(entry: AgentSelectionEntry): string {
  if (entry.agent) return entry.agent;
  const id = /\.([a-z0-9-]+)@/i.exec(entry.coord ?? "")?.[1];
  if (!id) return "An agent";
  return id.split("-").filter(Boolean).map((part) => part[0].toUpperCase() + part.slice(1)).join(" ");
}

/**
 * The badge's words: "View Analyst, asked by Ana: 20 buildings, 15 here", how
 * many of the values the view holds here (*here*) once the view counted them.
 * *count*: how many the view says they stand for, when that is not how many
 * they are (`AgentSelectionStatus`).
 */
export function agentSelectionText(
  entry: AgentSelectionEntry,
  here: number | null,
  count: number = entry.values.length,
  now: Date = new Date(),
): string {
  const asked = entry.asker?.name ? `, asked by ${entry.asker.name}${askedWhen(entry.at, now)}` : "";
  const shown = here === null ? "" : `, ${here} here`;
  return `${agentNameOf(entry)}${asked}: ${count} ${selectionNoun(entry.field, count)}${shown}`;
}

/** The badge's words when the view no longer has the entry's key field. */
export function agentSelectionGoneText(entry: AgentSelectionEntry, kind: AgentSelectionView): string {
  const count = entry.values.length;
  return `${agentNameOf(entry)}’s ${count} ${selectionNoun(entry.field, count)}: this ${kind} no longer has ${entry.field}`;
}

/** What kind of view shows a selection, as the badge names it. */
export type AgentSelectionView = "chart" | "map";

/**
 * What a view of this tab shows of its entry: `shown`, `dismissed` (a
 * person's own selection replaced it in this tab, until Show), or `gone`
 * (the view no longer has the entry's key field). *here*: how many of the
 * entry's values the view's rows hold. *count*: how many the entry stands for
 * in this view, when that is not how many values it holds: the ids of map
 * tiles stand for tiles of the map's own zoom, and *here* is then how many of
 * those the map lights.
 */
export interface AgentSelectionStatus {
  changeId: string;
  state: "shown" | "dismissed" | "gone";
  here: number | null;
  count?: number;
  kind: AgentSelectionView;
}

const statuses = new Map<string, AgentSelectionStatus>();
const showers = new Map<string, () => void>();
const listeners = new Set<() => void>();
/** The changes each view of this tab showed, by view and change. */
const shownChanges = new Set<string>();
/** The changes this tab waits for a view to show, to write them into the tags on it, by view and change. */
const awaitedChanges = new Set<string>();
const keyOf = (nodeId: string, view: string) => JSON.stringify([nodeId, view]);
const changeKeyOf = (nodeId: string, view: string, changeId: string) => JSON.stringify([nodeId, view, changeId]);

const sameStatus = (a: AgentSelectionStatus | undefined, b: AgentSelectionStatus | null) =>
  a === undefined
    ? b === null
    : b !== null && a.changeId === b.changeId && a.state === b.state && a.here === b.here && a.count === b.count
      && a.kind === b.kind;

/** Tell what the view *view* of the node *nodeId* shows of its entry, or null for nothing. */
export function setAgentSelectionStatus(nodeId: string, view: string, status: AgentSelectionStatus | null): void {
  const key = keyOf(nodeId, view);
  if (status?.state === "shown") shownChanges.add(changeKeyOf(nodeId, view, status.changeId));
  if (sameStatus(statuses.get(key), status)) return;
  if (status === null) statuses.delete(key);
  else statuses.set(key, status);
  for (const listener of [...listeners]) listener();
}

/** Whether the view *view* of the node *nodeId* showed the change
 * *changeId* in this tab: an Undo of it takes it off, where the Undo of an
 * agent's clear (a change no entry holds) brings one back. */
export function agentChangeWasShown(nodeId: string, view: string, changeId: string): boolean {
  return shownChanges.has(changeKeyOf(nodeId, view, changeId));
}

/**
 * This tab asked for the change *changeId* in the view *view* of the node
 * *nodeId*, and writes its selection into the tags on the view once the view
 * shows it. Until then those hold an older one, so a view drawn meanwhile
 * shows the agent's. Returns the way to say that the wait is over.
 */
export function awaitAgentSelection(nodeId: string, view: string, changeId: string): () => void {
  const key = changeKeyOf(nodeId, view, changeId);
  awaitedChanges.add(key);
  return () => {
    awaitedChanges.delete(key);
  };
}

/** Whether this tab waits for the view *view* of the node *nodeId* to show the change *changeId* (`awaitAgentSelection`). */
export function agentSelectionAwaited(nodeId: string, view: string, changeId: string): boolean {
  return awaitedChanges.has(changeKeyOf(nodeId, view, changeId));
}

/** What the view *view* of the node *nodeId* shows of its entry, if it said. */
export function agentSelectionStatus(nodeId: string, view: string): AgentSelectionStatus | undefined {
  return statuses.get(keyOf(nodeId, view));
}

/** Hear every change of what a view shows; returns the way to stop. */
export function subscribeAgentSelections(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** How the view *view* of the node *nodeId* shows its entry again; returns the way to stop. */
export function onShowAgentSelection(nodeId: string, view: string, show: () => void): () => void {
  const key = keyOf(nodeId, view);
  showers.set(key, show);
  return () => {
    if (showers.get(key) === show) showers.delete(key);
  };
}

/** Ask the view *view* of the node *nodeId* to show its entry again (the badge's Show). */
export function showAgentSelection(nodeId: string, view: string): void {
  showers.get(keyOf(nodeId, view))?.();
}

/**
 * How a behavior puts the agent's selection the dataflow holds for the view
 * *view* of the node *nodeId* back in that view in this tab, which it
 * registers beside its hook (registry/behaviorRegistry `registerBehavior`):
 * the badge's Show goes through it. A behavior that registers none puts no
 * agent's selection back.
 */
export type BehaviorSelection = (nodeId: string, view: string) => void;

/** The way the built-in behaviors register to put an agent's selection back:
 * by what the node's mounted view handed over (`onShowAgentSelection`). A tab
 * that holds no view of the node puts nothing back. */
export const selectionInTheMountedView: BehaviorSelection = (nodeId, view) => showAgentSelection(nodeId, view);

/** Forget every view, between tests. */
export function resetAgentSelections(): void {
  statuses.clear();
  showers.clear();
  listeners.clear();
  shownChanges.clear();
  awaitedChanges.clear();
}
