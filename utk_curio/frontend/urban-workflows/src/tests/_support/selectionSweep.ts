/**
 * The seeded sweep of random dataflows of
 * tests/providers/interactionEdgeRouting.test.tsx: the dataflows it makes, the
 * steps it takes, and its oracle, what each view lights by the rule. The
 * oracle keeps a record of its own of each node's selection, view by view,
 * and walks the edges its own way; it imports nothing of the routing
 * (providers/flow/interactionRoutes), so the same seeds can run against
 * another commit's routing too.
 *
 * The rule: a view lights the newest selection that reaches it. A selection
 * reaches a view over a route straight from the node it was made in, or along
 * a chain of nodes that pass selections on and are no Data Pools, with the
 * stops of the routing: never back over the edge it came by, never into its
 * own node, and out of a view's dot only when it reached that view or the
 * whole node. Its time is its view's: a view whose selects changed is newer
 * than every selection before it, the one made now last; one told again
 * unchanged keeps its time; one a chart puts back after a run takes the time
 * it had before the run emptied it. A selection that picks nothing counts
 * only straight from its node, over a route that was there when it was told:
 * it darkens what it reached then, and nothing further.
 */
import { NodeType, VisInteractionType } from '../../constants';
import {
  interactionHandleOr,
  interactionHandleView,
  interactionViewHandle,
  isInteractionHandle,
} from '../../contracts/interactionEdges';
import { isActiveSelect } from '../../utils/selectionMatch';

/** The kinds of node a dataflow of the sweep is made of. */
export type SweepKind = 'vega' | 'autk' | 'pool' | 'simple';

/** One select of a node's report, as the node reports it. */
export type SweepSelect = {
  type: string;
  data: number[];
  priority?: number;
  source: string;
  layerRef?: string;
  drawnAgain?: boolean;
};

/** A node's report: its selects, by key. */
export type SweepDetails = Record<string, SweepSelect>;

/** An edge as the canvas holds it. */
export type SweepEdge = {
  source: string;
  target: string;
  sourceHandle?: string | null;
  targetHandle?: string | null;
};

/** A selection a view lights: the node it was made in and the selects that reach the view. */
export type SweepDelivery = { nodeId: string; details: SweepDetails; priority: number };

/** The kinds of node a dataflow is made of, a chart twice as often. */
export const SWEEP_KINDS: readonly SweepKind[] = ['vega', 'vega', 'autk', 'pool', 'simple'];

/** The two views of each Autark node, by their dots. */
export const SWEEP_VIEWS: readonly string[] = ['u', 'v'];

/** mulberry32: numbers in [0, 1), the same ones for the same seed. */
export function mulberry32(seed: number): () => number {
  let state = seed | 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** One of *items*, drawn by *rand*. */
function oneOf<T>(rand: () => number, items: readonly T[]): T {
  return items[Math.floor(rand() * items.length)];
}

/**
 * A dataflow of the sweep: three to six nodes, `n0` on, each of a kind; what
 * each node that is no pool reports as it first draws, in their order (a
 * pick, three times in ten, else its selects empty); and how many steps it
 * takes, ten to fifteen.
 */
export function sweepDataflow(rand: () => number): {
  kinds: Map<string, SweepKind>;
  firstReports: Array<[string, SweepDetails]>;
  steps: number;
} {
  const kinds = new Map<string, SweepKind>();
  const count = 3 + Math.floor(rand() * 4);
  for (let index = 0; index < count; index++) kinds.set(`n${index}`, oneOf(rand, SWEEP_KINDS));
  const steps = 10 + Math.floor(rand() * 6);
  const firstReports: Array<[string, SweepDetails]> = [];
  for (const [id, kind] of kinds) {
    if (kind === 'pool') continue;
    const picks = rand() < 0.3;
    firstReports.push([id, reportOf(kind, rand, picks)]);
  }
  return { kinds, firstReports, steps };
}

/** A Vega-Lite chart's select reported empty, as a compile reports it (hook/useVega). */
const compiled = (): SweepDetails => ({
  pick: { type: VisInteractionType.UNDETERMINED, data: [], source: NodeType.VIS_VEGA },
});

/**
 * What a node of *kind*, no pool, reports: a pick of one of five rows when
 * *picks*, else its selects empty. A chart's empty select is the one its
 * compile reports. An Autark node sends every view's select under the view's
 * key (utils/autkSelects), the one made now at priority 1, each other view's
 * picked or not.
 */
export function reportOf(kind: SweepKind, rand: () => number, picks: boolean): SweepDetails {
  const row = Math.floor(rand() * 5);
  if (kind === 'autk') {
    const made = oneOf(rand, SWEEP_VIEWS);
    const details: SweepDetails = {};
    for (const view of SWEEP_VIEWS) {
      const picked = picks && (view === made || rand() < 0.5);
      details[`autk_selection@${view}`] = {
        type: picked ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
        data: picked ? [view === made ? row : Math.floor(rand() * 5)] : [],
        priority: view === made ? 1 : 0,
        source: NodeType.AUTK_GRAMMAR,
        layerRef: 'input_0',
      };
    }
    return details;
  }
  if (kind === 'simple') {
    return {
      images_click: {
        type: picks ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
        data: picks ? [row] : [],
        priority: 1,
        source: NodeType.VIS_SIMPLE,
      },
    };
  }
  return picks
    ? { pick: { type: VisInteractionType.POINT, data: [row], priority: 1, source: NodeType.VIS_VEGA } }
    : compiled();
}

/** *details* told again unchanged: an Autark node's with one of its views made now, at priority 1, the others at 0. */
export function toldAgain(kind: SweepKind, details: SweepDetails, rand: () => number): SweepDetails {
  const again: SweepDetails = JSON.parse(JSON.stringify(details));
  const keys = Object.keys(again);
  if (kind !== 'autk' || keys.length === 0) return again;
  const made = oneOf(rand, keys);
  for (const key of keys) again[key] = { ...again[key], priority: key === made ? 1 : 0 };
  return again;
}

/** What the sweep does next. */
export type SweepStep =
  /** One report, or two told in one render. */
  | { kind: 'tell'; reports: Array<[string, SweepDetails]> }
  /** A node's latest report told again, unchanged. */
  | { kind: 'again'; id: string; details: SweepDetails }
  /** A chart run again: its compile's empty select, then its selection put back (#884), each in a render of its own. */
  | { kind: 'run'; id: string; compiled: SweepDetails; back: SweepDetails }
  /** An interaction edge drawn, on a node's own dot or a view's. */
  | { kind: 'link'; source: string; target: string; sourceHandle: string; targetHandle: string }
  /** The edge at *index* of the canvas's edges deleted. */
  | { kind: 'unlink'; index: number }
  /** A node deleted, with its edges. */
  | { kind: 'delete'; id: string }
  | { kind: 'none' };

/** The canvas a step is drawn from. */
export type SweepCanvas = {
  /** The nodes on the canvas, in their order. */
  ids: readonly string[];
  kinds: ReadonlyMap<string, SweepKind>;
  edges: readonly SweepEdge[];
  /** Each node's latest report. */
  latest: ReadonlyMap<string, SweepDetails>;
};

/**
 * The sweep's next step on *canvas*: a report that picks or not, two in one
 * render, a report told again unchanged, a chart run again, an edge drawn or
 * deleted, a node deleted. The canvas refuses an edge between two Simple
 * Views and adds no edge it holds, so neither is drawn.
 */
export function nextStep(rand: () => number, canvas: SweepCanvas): SweepStep {
  const what = rand();
  const kindOf = (id: string): SweepKind => canvas.kinds.get(id) ?? 'vega';
  const senders = canvas.ids.filter((id) => kindOf(id) !== 'pool');
  if (what < 0.5 && senders.length === 0) return { kind: 'none' };
  if (what < 0.3) {
    const id = oneOf(rand, senders);
    return { kind: 'tell', reports: [[id, reportOf(kindOf(id), rand, what < 0.2)]] };
  }
  if (what < 0.38) {
    const first = oneOf(rand, senders);
    const firstReport = reportOf(kindOf(first), rand, rand() < 0.5);
    const second = oneOf(rand, senders);
    return { kind: 'tell', reports: [[first, firstReport], [second, reportOf(kindOf(second), rand, rand() < 0.5)]] };
  }
  if (what < 0.44) {
    const told = senders.filter((id) => canvas.latest.has(id));
    if (told.length === 0) return { kind: 'none' };
    const id = oneOf(rand, told);
    return { kind: 'again', id, details: toldAgain(kindOf(id), canvas.latest.get(id) ?? {}, rand) };
  }
  if (what < 0.5) {
    const charts = senders.filter((id) => kindOf(id) === 'vega' && isActiveSelect(canvas.latest.get(id)?.pick));
    if (charts.length === 0) return { kind: 'none' };
    const id = oneOf(rand, charts);
    const rows = canvas.latest.get(id)?.pick?.data ?? [];
    // A put-back the chart cannot draw is told empty (hook/useVega).
    const back = rand() < 0.8 ? [...rows] : [];
    return {
      kind: 'run',
      id,
      compiled: compiled(),
      back: { pick: { type: VisInteractionType.POINT, data: back, priority: 1, source: NodeType.VIS_VEGA, drawnAgain: true } },
    };
  }
  if (what < 0.82) {
    if (canvas.ids.length < 2) return { kind: 'none' };
    const source = oneOf(rand, canvas.ids);
    const target = oneOf(rand, canvas.ids.filter((id) => id !== source));
    // A node's own dot, or the dot of one of its views.
    const sourceHandle = interactionViewHandle(kindOf(source) === 'autk' && rand() < 0.5 ? oneOf(rand, SWEEP_VIEWS) : null);
    const targetHandle = interactionViewHandle(kindOf(target) === 'autk' && rand() < 0.5 ? oneOf(rand, SWEEP_VIEWS) : null);
    if (kindOf(source) === 'simple' && kindOf(target) === 'simple') return { kind: 'none' };
    const held = canvas.edges.some((edge) => edge.source === source && edge.target === target
      && interactionHandleOr(edge.sourceHandle) === sourceHandle && interactionHandleOr(edge.targetHandle) === targetHandle);
    return held ? { kind: 'none' } : { kind: 'link', source, target, sourceHandle, targetHandle };
  }
  if (what < 0.92) {
    if (canvas.edges.length === 0) return { kind: 'none' };
    return { kind: 'unlink', index: Math.floor(rand() * canvas.edges.length) };
  }
  if (canvas.ids.length <= 2) return { kind: 'none' };
  return { kind: 'delete', id: oneOf(rand, canvas.ids) };
}

// ---- The oracle ----------------------------------------------------------

/** One way an edge carries selections: out of a node, or one of its views, into a node, or one of its views. */
type Route = { from: string; fromView: string | null; to: string; toView: string | null; key: string };

/** The routes of the edges among *edges* between two interaction dots (contracts/interactionEdges), each once: from each end into the other. */
function routesOf(edges: readonly SweepEdge[]): Route[] {
  const routes: Route[] = [];
  const seen = new Set<string>();
  for (const edge of edges) {
    if (!isInteractionHandle(edge.sourceHandle) || !isInteractionHandle(edge.targetHandle)) continue;
    const sourceView = interactionHandleView(edge.sourceHandle);
    const targetView = interactionHandleView(edge.targetHandle);
    const both: Array<Omit<Route, 'key'>> = [
      { from: edge.source, fromView: sourceView, to: edge.target, toView: targetView },
      { from: edge.target, fromView: targetView, to: edge.source, toView: sourceView },
    ];
    for (const route of both) {
      const key = JSON.stringify([route.from, route.fromView, route.to, route.toView]);
      if (seen.has(key)) continue;
      seen.add(key);
      routes.push({ ...route, key });
    }
  }
  return routes;
}

/** The view of its node a select is a selection of: an Autark view's, by its key, else the node's one view, `''`. */
const viewOfSelect = (key: string): string => (key.startsWith('autk_selection') ? key : '');

/** The key of the select of *details* a view lights: the last at priority 1. */
function litKeyOf(details: SweepDetails): string | undefined {
  let lit: string | undefined;
  for (const [key, select] of Object.entries(details)) {
    if (select?.priority === 1) lit = key;
  }
  return lit;
}

/** The rows a view lights of *details*, as text: those of its lit select, none when that picks nothing. */
function litRowsOf(details: SweepDetails): string {
  const key = litKeyOf(details);
  return key !== undefined && isActiveSelect(details[key]) ? JSON.stringify(details[key].data) : '';
}

/** What a route out of the view *fromView* (none for a node's own dot) carries of *details*: every select out of the node's own dot, else that view's alone, as the one lit; nothing when the view holds no select. */
function carriedOut(details: SweepDetails, fromView: string | null): SweepDetails | null {
  if (fromView === null) return details;
  const key = `autk_selection@${fromView}`;
  const select = details[key];
  return select === undefined ? null : { [key]: { ...select, priority: 1 } };
}

/** What a selection gives a node: into the whole node or one of its views, the selects that went, and the routes straight from its node that gave them. */
type Reached = { to: string; toView: string | null; details: SweepDetails; straight: Route[] };

/** Where *sender*'s selection *details* goes over *routes*: its own walk, with the routing's stops. */
function walk(
  sender: string,
  details: SweepDetails,
  routes: readonly Route[],
  isPool: (id: string) => boolean,
  passesOn: (id: string) => boolean,
): Reached[] {
  const found = new Map<string, Reached>();
  if (isPool(sender)) return [];
  // *out*: the view the selection left its node by, which fixes what went.
  const reach = (to: string, toView: string | null, out: string, went: SweepDetails, straight?: Route) => {
    const key = JSON.stringify([to, toView, out]);
    const entry = found.get(key) ?? { to, toView, details: went, straight: [] };
    if (straight) entry.straight.push(straight);
    found.set(key, entry);
  };
  const queue: Array<{ came: Route; out: string; went: SweepDetails }> = [];
  const walked = new Set<string>();
  const onFrom = (came: Route, out: string, went: SweepDetails) => {
    if (!passesOn(came.to)) return;
    const key = JSON.stringify([out, came.key]);
    if (walked.has(key)) return;
    walked.add(key);
    queue.push({ came, out, went });
  };
  for (const route of routes) {
    if (route.from !== sender) continue;
    const went = carriedOut(details, route.fromView);
    if (went === null) continue;
    const out = JSON.stringify(route.fromView);
    reach(route.to, route.toView, out, went, route);
    if (route.to !== sender && !isPool(route.to)) onFrom(route, out, went);
  }
  for (let next = 0; next < queue.length; next++) {
    const { came, out, went } = queue[next];
    for (const route of routes) {
      if (route.from !== came.to || route.to === sender || isPool(route.to)) continue;
      if (route.to === came.from && route.fromView === came.toView && route.toView === came.fromView) continue;
      if (route.fromView !== null && came.toView !== null && route.fromView !== came.toView) continue;
      reach(route.to, route.toView, out, went);
      onFrom(route, out, went);
    }
  }
  return [...found.values()];
}

/** What the oracle holds of one view of a node's selection: its selects as told, whether one picks something, and its time. */
type Told = { selects: string; picks: boolean; at: number; cleared?: number };

/** *selects* as a time compares them: each select but its priority and its put-back mark. */
function toldText(selects: Array<[string, SweepSelect]>): string {
  return JSON.stringify(selects.map(([key, select]) => {
    const { priority, drawnAgain, ...rest } = select;
    void priority;
    void drawnAgain;
    return [key, rest];
  }));
}

/** By node, then by view (`''` for a node of one view): what it lights. */
export type SweepLit = Map<string, Map<string, SweepDelivery | null>>;

/**
 * The rule, kept apart from the routing: each node's selection, view by view,
 * with its time, the time each route came, and what each view lights.
 */
export class SelectionOracle {
  clock = 0;
  /** Each node's selection, by view. */
  told = new Map<string, Map<string, Told>>();
  /** Each node's latest report. */
  latest = new Map<string, SweepDetails>();
  /** When each route came, by its key. */
  came = new Map<string, number>();

  /** The node *sender* reports *details*. */
  report(sender: string, details: SweepDetails): void {
    const before = this.told.get(sender) ?? new Map<string, Told>();
    const after = new Map<string, Told>();
    const byView = new Map<string, Array<[string, SweepSelect]>>();
    for (const [key, select] of Object.entries(details)) {
      const view = viewOfSelect(key);
      byView.set(view, [...(byView.get(view) ?? []), [key, select]]);
    }
    const changed: Array<[string, Array<[string, SweepSelect]>]> = [];
    for (const [view, selects] of byView) {
      const was = before.get(view);
      const now = toldText(selects);
      const picks = selects.some(([, select]) => isActiveSelect(select));
      if (was !== undefined && was.selects === now) after.set(view, was);
      else if (was?.cleared !== undefined && selects.some(([, select]) => select.drawnAgain === true)) {
        after.set(view, { selects: now, picks, at: was.cleared, cleared: was.cleared });
      } else changed.push([view, selects]);
    }
    // The view whose select was made now, at priority 1, changes last.
    const madeNow = (selects: Array<[string, SweepSelect]>) => (selects.some(([, select]) => select.priority === 1) ? 1 : 0);
    changed.sort((a, b) => madeNow(a[1]) - madeNow(b[1]));
    for (const [view, selects] of changed) {
      const was = before.get(view);
      const picks = selects.some(([, select]) => isActiveSelect(select));
      const cleared = was !== undefined && was.picks && !picks ? was.at : was?.cleared;
      this.clock += 1;
      after.set(view, { selects: toldText(selects), picks, at: this.clock, ...(cleared === undefined ? {} : { cleared }) });
    }
    this.told.set(sender, after);
    this.latest.set(sender, details);
  }

  /** The edges are *edges* now: each route new among them came after every selection told before. */
  edgesNow(edges: readonly SweepEdge[]): void {
    const routes = routesOf(edges);
    const keys = new Set(routes.map((route) => route.key));
    for (const key of [...this.came.keys()]) {
      if (!keys.has(key)) this.came.delete(key);
    }
    const fresh = routes.filter((route) => !this.came.has(route.key));
    if (fresh.length === 0) return;
    this.clock += 1;
    for (const route of fresh) this.came.set(route.key, this.clock);
  }

  /** The time of what *details*, *sender*'s, lights: its lit select's view's, else the newest of its views'. */
  timeOf(sender: string, details: SweepDetails): number {
    const told = this.told.get(sender);
    const lit = litKeyOf(details);
    if (lit !== undefined) return told?.get(viewOfSelect(lit))?.at ?? 0;
    let newest = 0;
    for (const key of Object.keys(details)) newest = Math.max(newest, told?.get(viewOfSelect(key))?.at ?? 0);
    return newest;
  }

  /**
   * What each node of *ids* that is no pool lights over *edges*: for the
   * whole node, or for each view *viewsOf* gives an Autark node, the newest
   * selection that reaches it, none when none does. A node of one view takes
   * a selection into any of its dots; a node of several views takes one into
   * its own dot in every view. *ties*, when given, gets each view two
   * selections of one time but of other rows reach: none should.
   */
  lights(
    edges: readonly SweepEdge[],
    ids: readonly string[],
    kindOf: (id: string) => SweepKind,
    viewsOf: (id: string) => readonly string[],
    ties?: string[],
  ): SweepLit {
    const routes = routesOf(edges);
    const here = new Set(ids);
    const isPool = (id: string) => here.has(id) && kindOf(id) === 'pool';
    const passesOn = (id: string) => here.has(id) && kindOf(id) !== 'simple';
    const reaching = new Map<string, Array<{ time: number; delivery: SweepDelivery }>>();
    for (const [sender, details] of this.latest) {
      for (const reached of walk(sender, details, routes, isPool, passesOn)) {
        if (!here.has(reached.to) || isPool(reached.to)) continue;
        const time = this.timeOf(sender, reached.details);
        const picks = litRowsOf(reached.details) !== '';
        if (!picks && !reached.straight.some((route) => (this.came.get(route.key) ?? Infinity) < time)) continue;
        const views = viewsOf(reached.to);
        const into = views.length === 0 ? [''] : reached.toView === null ? views : views.filter((view) => view === reached.toView);
        for (const view of into) {
          const key = JSON.stringify([reached.to, view]);
          reaching.set(key, [...(reaching.get(key) ?? []), { time, delivery: { nodeId: sender, details: reached.details, priority: 1 } }]);
        }
      }
    }
    const lit: SweepLit = new Map();
    for (const id of ids) {
      if (isPool(id)) continue;
      const views = viewsOf(id).length === 0 ? [''] : viewsOf(id);
      const byView = new Map<string, SweepDelivery | null>();
      for (const view of views) {
        let newest: { time: number; delivery: SweepDelivery } | undefined;
        for (const candidate of reaching.get(JSON.stringify([id, view])) ?? []) {
          if (newest !== undefined && candidate.time === newest.time
            && litRowsOf(candidate.delivery.details) !== litRowsOf(newest.delivery.details)) {
            ties?.push(JSON.stringify({ id, view, newest, candidate }));
          }
          if (newest === undefined || candidate.time > newest.time) newest = candidate;
        }
        byView.set(view, newest?.delivery ?? null);
      }
      lit.set(id, byView);
    }
    return lit;
  }
}

/** What a node lights as text, view by view (*views*, none for a node of one view): `[1,2]`, or `dark` for no row; `u:[1] v:dark` for several views. */
export function litText(views: readonly string[], rowsOf: (view: string) => number[]): string {
  const text = (rows: number[]) => (rows.length > 0 ? JSON.stringify(rows) : 'dark');
  return views.length === 0 ? text(rowsOf('')) : views.map((view) => `${view}:${text(rowsOf(view))}`).join(' ');
}
