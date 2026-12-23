/**
 * The views an Autark document declares, read from the document as its node
 * holds it, before its chips are resolved and before it runs: its maps in the
 * order of `map`, then its plots in the order of `plot`, the order
 * autk-grammar's `arrangeViews` gives their panes. Each with its `id`, when it
 * has one, and the table it is picked or brushed on: a map's first layer that
 * picks (`isPick`), else its first, and a plot's `dataRef`. A map whose tiles
 * people select (`autkTilePicks`) is picked on them, and on no table.
 *
 * Light, so the canvas reads it without the grammar: an Autark node's dots
 * (one per view with an `id`, adapters/node/autkGrammarBehavior) and the views
 * a selection tag can name (hook/useSelectionViews).
 */
import { autkTableNamed, autkTilePicks } from "../contracts/autkGrammar";
import { withChipPlaceholders } from "./references/codeReferences";

export type DocumentView = {
  kind: "map" | "plot";
  /** The view's place among the views of its kind. */
  index: number;
  id?: string;
  /** The table the view is picked or brushed on. */
  table?: string;
  /** Whether people select the map's tiles, in place of a table's rows. */
  tiles?: true;
};

/** *value* as a list: none is an empty list, and one object a list of one. */
function asList(value: unknown): any[] {
  if (value === undefined || value === null) return [];
  return Array.isArray(value) ? value : [value];
}

const idOf = (entry: any): string | undefined =>
  typeof entry?.id === "string" && entry.id !== "" ? entry.id : undefined;

/** The table a map is picked on: its first layer that picks, else its first. */
function pickTableOf(entry: any): string | undefined {
  const refs: any[] = Array.isArray(entry?.layerRefs) ? entry.layerRefs : [];
  return autkTableNamed((refs.find((ref) => ref?.isPick) ?? refs[0])?.dataRef);
}

/** The views of the document *written*, maps first; null when it does not read as a document, as while it is typed. */
export function documentViews(written: unknown): DocumentView[] | null {
  if (typeof written !== "string" || written.trim() === "") return null;
  let spec: any;
  try {
    spec = JSON.parse(withChipPlaceholders(written));
  } catch {
    return null;
  }
  if (!spec || typeof spec !== "object" || Array.isArray(spec)) return null;
  const views: DocumentView[] = [];
  const ofTiles = new Set(autkTilePicks(spec).map(({ index }) => index));
  asList(spec.map).forEach((entry, index) => {
    const table = pickTableOf(entry);
    const picked = ofTiles.has(index) ? { tiles: true as const } : table ? { table } : {};
    views.push({ kind: "map", index, ...(idOf(entry) ? { id: idOf(entry) } : {}), ...picked });
  });
  asList(spec.plot).forEach((entry, index) => {
    const table = autkTableNamed(entry?.dataRef);
    views.push({ kind: "plot", index, ...(idOf(entry) ? { id: idOf(entry) } : {}), ...(table ? { table } : {}) });
  });
  return views;
}

/**
 * The ids of the views of a node of several views that have one, in their
 * panes' order, each once: the views an interaction edge can name by a dot.
 * None for a node of one view, whose own dot is its view's. Null when the
 * document does not read.
 */
export function viewDotIds(written: unknown): string[] | null {
  const views = documentViews(written);
  if (views === null) return null;
  if (views.length < 2) return [];
  return [...new Set(views.map((view) => view.id).filter((id): id is string => id !== undefined))];
}
