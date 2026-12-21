/**
 * The seeded sweep of random dataflows of
 * tests/providers/interactionEdgeRouting.test.tsx: the dataflows it makes, the
 * steps it takes, what each node sends as the node that sends it keeps its
 * own selection (`SweepSenders`), and its oracle, what each view lights by
 * the rule. The oracle keeps a record of its own of each node's selection,
 * view by view, and walks the edges its own way; it imports nothing of the
 * routing (providers/flow/interactionRoutes), so the same seeds can run
 * against another commit's routing too.
 *
 * The rule, as the guides tell it: a view lights the newest selection that
 * reaches it. A selection reaches a view over a route straight from the node
 * it was made in, or along a chain of nodes that pass selections on and are
 * no Data Pools, with the stops of the routing: never back over the edge it
 * came by, never into its own node, and out of a view's dot only when it
 * reached that view or the whole node. A view of an Autark node with no id
 * has no dot: only what reaches the whole node reaches it. Its time is its
 * view's. A pick or a clear a person makes is newer than every selection
 * before it, made again or not, the one made now last. A chart drawn again
 * with no selection of its own, and a view's select sent again beside another
 * view's pick, keep their time: two selects that pick nothing hold the same,
 * whatever their type. A selection a chart puts back after a run takes the
 * time it had before the run emptied it. A view an Autark node's redraw
 * forgot keeps what it last held, and its time. A selection that picks
 * nothing counts only straight from its node, over a route that was there
 * when it was told: it darkens what it reached then, and nothing further.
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
export type SweepKind = 'vega' | 'autk' | 'pool' | 'simple' | 'editor';

/** One select of a node's report, as the node reports it. */
export type SweepSelect = {
  type: string;
  data: unknown[];
  priority?: number;
  source?: string;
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
export const SWEEP_KINDS: readonly SweepKind[] = ['vega', 'vega', 'autk', 'pool', 'simple', 'editor'];

/** The views of each Autark node that have a dot, by their ids: a map, u, and a plot, v. */
const SWEEP_VIEWS: readonly string[] = ['u', 'v'];

/** Each Autark node's document: the map u, the plot v, and a plot with no id, which has no dot (utils/autkDocumentViews `viewDotIds`). */
export const SWEEP_DOCUMENT = JSON.stringify({
  map: [{ id: 'u', layerRefs: [{ dataRef: 'input_0', isPick: true }] }],
  plot: [{ id: 'v', dataRef: 'input_0' }, { dataRef: 'input_0' }],
});

/** Each view of an Autark node a reader lights, as the test names it: by its id, else by its pane, `plot:1` for the plot with no id. */
export const SWEEP_TARGETS: readonly string[] = ['u', 'v', 'plot:1'];

/** The key each view of an Autark node sends its select under (utils/autkSelects `autkSelectionKey`): by its id, else by its place among the node's views, maps first (adapters/node/autkGrammarBehavior.tsx:180-187). */
const VIEW_KEYS: Readonly<Record<string, string>> = { u: 'autk_selection@u', v: 'autk_selection@v', 'plot:1': 'autk_selection#2' };

/** The two params of each chart, each a point select (hook/useVega `viewSelects`). */
const PARAMS: readonly string[] = ['pick', 'hover'];

/** The table every Autark select and Map Editor selection names. */
const TABLE = 'input_0';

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

/** One of five rows, drawn by *rand*. */
const aRow = (rand: () => number): number => Math.floor(rand() * 5);

const copy = (details: SweepDetails): SweepDetails => JSON.parse(JSON.stringify(details));

/**
 * What each node of a dataflow keeps of its own selection, as the node that
 * sends it keeps it, and what it sends: a chart its params' selects
 * (hook/useVega `interactionsRef`) and its selection tag (#884); an Autark
 * node each view's select, oldest first (adapters/node/autkGrammarBehavior
 * `heldSelectsRef`); a Map Editor node what it sent last
 * (components/editFeatures/EditFeaturesBody `sentRef`); a Simple View its
 * selects (adapters/node/simpleVisBehavior `interactionsRef`). Each method
 * that a person's act or a node's draw calls gives what the node sends, as it
 * sends it, or null when it sends nothing.
 */
export class SweepSenders {
  private readonly charts = new Map<string, SweepDetails>();
  /** The pick a chart's selection tag holds (utils/references/selectionTags), which a run puts back. */
  private readonly tags = new Map<string, { param: string; rows: number[] }>();
  private readonly held = new Map<string, Map<string, SweepSelect>>();
  private readonly sent = new Map<string, string>();
  private readonly cards = new Map<string, SweepDetails>();
  /** The last pick of rows a person made in each node, which the same pick made again repeats. */
  private readonly picked = new Map<string, { at: string; rows: number[] }>();

  /**
   * What the node *id* of *kind* sends as it mounts and first draws: a chart
   * its selects as they start, none (hook/useVega.ts:516-518), then each
   * param's select empty, as its compile tells it; a Simple View its selects
   * as they start (adapters/node/simpleVisBehavior.tsx:308-312). An Autark
   * node sends nothing until a person picks (its first draw lost nothing), nor
   * does a Map Editor node with nothing picked
   * (components/editFeatures/EditFeaturesBody.tsx:284-288).
   */
  mounted(id: string, kind: SweepKind): SweepDetails[] {
    if (kind === 'vega') return [{}, this.compiled(id)];
    if (kind === 'simple') return [{}];
    return [];
  }

  /** A chart's compile: each param's select told empty, with no priority, in one send (hook/useVega.ts:1131-1141). */
  compiled(id: string): SweepDetails {
    let selects = this.charts.get(id) ?? {};
    for (const param of PARAMS) {
      selects = { ...selects, [param]: { type: VisInteractionType.UNDETERMINED, data: [], source: NodeType.VIS_VEGA } };
    }
    this.charts.set(id, selects);
    return copy(selects);
  }

  /** A person's click on *rows* in the chart's param *param*: that select at priority 1, every other as it holds it at 0, with no source (hook/useVega.ts:1054-1085). */
  chartPicks(id: string, param: string, rows: number[], drawnAgain = false): SweepDetails {
    const next: SweepDetails = {};
    for (const [key, select] of Object.entries(this.charts.get(id) ?? {})) {
      next[key] = { type: select.type, data: select.data, priority: 0 };
    }
    next[param] = { type: VisInteractionType.POINT, data: rows, priority: 1, source: NodeType.VIS_VEGA };
    // The put-back of a run is marked as the draw's (hook/useVega.ts:1004-1012).
    if (drawnAgain) next[param] = { ...next[param], drawnAgain: true };
    this.charts.set(id, next);
    if (!drawnAgain) {
      this.tags.set(id, { param, rows });
      this.picked.set(id, { at: param, rows });
    }
    return copy(next);
  }

  /** A person's click on no mark in the param *param*: that select told empty at priority 1, of the type it held, every other at 0 with its source (hook/useVega.ts:1020-1053). */
  chartClears(id: string, param: string, drawnAgain = false): SweepDetails {
    const held = this.charts.get(id) ?? {};
    const next: SweepDetails = {};
    for (const [key, select] of Object.entries(held)) {
      next[key] = { type: select.type, data: select.data, priority: 0, source: NodeType.VIS_VEGA };
    }
    next[param] = { type: held[param]?.type ?? VisInteractionType.UNDETERMINED, data: [], priority: 1, source: NodeType.VIS_VEGA };
    if (drawnAgain) next[param] = { ...next[param], drawnAgain: true };
    this.charts.set(id, next);
    if (this.tags.get(id)?.param === param) this.tags.delete(id);
    return copy(next);
  }

  /**
   * A chart run again: its compile's report, then, when its tag holds a pick,
   * the pick put back, marked as the draw's, four times in five; else, as
   * when the chart draws none of its rows, each param's select told empty,
   * marked, in one send, the last param's at priority 1, and the tag emptied
   * (hook/useVega.ts:1149-1163). Each report in a render of its own.
   */
  chartRuns(id: string, rand: () => number): SweepDetails[] {
    const reports = [this.compiled(id)];
    const tag = this.tags.get(id);
    if (tag === undefined) return reports;
    if (rand() < 0.8) {
      reports.push(this.chartPicks(id, tag.param, tag.rows, true));
      return reports;
    }
    let last: SweepDetails = {};
    for (const param of PARAMS) last = this.chartClears(id, param, true);
    this.tags.delete(id);
    reports.push(last);
    return reports;
  }

  /**
   * A person's pick of *rows* in the Autark view *view* (one of
   * `SWEEP_TARGETS`), none for a click on nothing: the node sends every
   * view's select it holds, oldest first, the one made now last at priority
   * 1 and every other at 0 (adapters/node/autkGrammarBehavior.tsx:509-525,
   * 2120-2149).
   */
  autkPicks(id: string, view: string, rows: number[]): SweepDetails {
    const key = VIEW_KEYS[view];
    const held = this.held.get(id) ?? new Map<string, SweepSelect>();
    held.delete(key);
    held.set(key, {
      type: rows.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
      data: rows,
      priority: 1,
      source: NodeType.AUTK_GRAMMAR,
      layerRef: TABLE,
    });
    this.held.set(id, held);
    if (rows.length > 0) this.picked.set(id, { at: view, rows });
    return copy(Object.fromEntries([...held].map(([other, select]) => [other, { ...select, priority: other === key ? 1 : 0 }])));
  }

  /** An Autark node drawn again: each view's select that held a selection told empty at priority 1, then every view forgotten, so its next pick sends none of them (adapters/node/autkGrammarBehavior.tsx:2196-2218). */
  autkRedrawn(id: string): SweepDetails | null {
    const lost = [...(this.held.get(id) ?? [])].filter(([, select]) => select.data.length > 0);
    this.held.set(id, new Map());
    if (lost.length === 0) return null;
    return Object.fromEntries(lost.map(([key, select]) => [key, {
      type: VisInteractionType.UNDETERMINED, data: [], priority: 1, source: NodeType.AUTK_GRAMMAR, layerRef: select.layerRef,
    }]));
  }

  /**
   * A Map Editor node's pick of the features *ids*, none for its Escape: its
   * selection names them by their id column (utils/editFeatures/mapEditSelection.ts:28-38,
   * components/editFeatures/LayerWorkbench.tsx:385-394), sent once for each
   * change: the same text twice in a row is not sent again
   * (components/editFeatures/EditFeaturesBody.tsx:280-294).
   */
  editorPicks(id: string, ids: number[]): SweepDetails | null {
    const details: SweepDetails = {
      autk_selection: {
        type: ids.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
        data: ids.map((osm_id) => ({ osm_id })),
        priority: 1,
        source: NodeType.EDIT_FEATURES,
        layerRef: TABLE,
      },
    };
    const text = JSON.stringify(details);
    if (this.sent.get(id) === text) return null;
    this.sent.set(id, text);
    if (ids.length > 0) this.picked.set(id, { at: '', rows: ids });
    return copy(details);
  }

  /** A person's click on the card of *row* in a Simple View: its card select made the latest, at priority 1, every other at 0 (adapters/node/simpleVisBehavior.tsx:324-330, utils/playerSelection `latestSelect`). */
  cardClicked(id: string, row: number): SweepDetails {
    const next: SweepDetails = {};
    for (const [key, select] of Object.entries(this.cards.get(id) ?? {})) next[key] = { ...select, priority: 0 };
    next.images_click = { type: VisInteractionType.POINT, data: [row], source: NodeType.VIS_SIMPLE, priority: 1 };
    this.cards.set(id, next);
    this.picked.set(id, { at: '', rows: [row] });
    return copy(next);
  }

  /** A person's pick or clear in the node *id* of *kind*, as *rand* draws it. */
  personActs(id: string, kind: SweepKind, rand: () => number): SweepDetails | null {
    const picks = rand() < 0.75;
    if (kind === 'vega') return picks ? this.chartPicks(id, oneOf(rand, PARAMS), [aRow(rand)]) : this.chartClears(id, oneOf(rand, PARAMS));
    if (kind === 'autk') return this.autkPicks(id, oneOf(rand, SWEEP_TARGETS), picks ? [aRow(rand)] : []);
    if (kind === 'editor') return this.editorPicks(id, picks ? [aRow(rand)] : []);
    if (kind === 'simple') return this.cardClicked(id, aRow(rand));
    return null;
  }

  /** The node's last pick of rows made again by a person, the same rows in the same place; a Map Editor node does not send it again unless it sent something else since. */
  pickedAgain(id: string, kind: SweepKind): SweepDetails | null {
    const last = this.picked.get(id);
    if (last === undefined) return null;
    if (kind === 'vega') return this.chartPicks(id, last.at, [...last.rows]);
    if (kind === 'autk') return this.autkPicks(id, last.at, [...last.rows]);
    if (kind === 'editor') return this.editorPicks(id, [...last.rows]);
    if (kind === 'simple') return this.cardClicked(id, last.rows[0]);
    return null;
  }
}

/**
 * A dataflow of the sweep: three to six nodes, `n0` on, each of a kind; what
 * each node that is no pool reports as it mounts and first draws, in their
 * order, then, three times in ten, a person's pick or clear in it
 * (*senders*); and how many steps it takes, ten to fifteen.
 */
export function sweepDataflow(rand: () => number, senders: SweepSenders): {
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
    for (const report of senders.mounted(id, kind)) firstReports.push([id, report]);
    if (rand() < 0.3) {
      const report = senders.personActs(id, kind, rand);
      if (report !== null) firstReports.push([id, report]);
    }
  }
  return { kinds, firstReports, steps };
}

/** What the sweep does next. */
export type SweepStep =
  /** One report, or two told in one render. */
  | { kind: 'tell'; reports: Array<[string, SweepDetails]> }
  /** A chart run again: its compile's report, then its selection put back, each in a render of its own. */
  | { kind: 'run'; id: string; reports: SweepDetails[] }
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
};

/**
 * The sweep's next step on *canvas*, each report as its node sends it
 * (*senders*): a person's pick or clear, two in one render, the same pick
 * made again, a chart run again, an Autark node drawn again, an edge drawn or
 * deleted, a node deleted. The canvas refuses an edge between two Simple
 * Views and adds no edge it holds, so neither is drawn.
 */
export function nextStep(rand: () => number, canvas: SweepCanvas, senders: SweepSenders): SweepStep {
  const what = rand();
  const kindOf = (id: string): SweepKind => canvas.kinds.get(id) ?? 'vega';
  const sending = canvas.ids.filter((id) => kindOf(id) !== 'pool');
  const tell = (reports: Array<[string, SweepDetails | null]>): SweepStep => {
    const sent = reports.filter((report): report is [string, SweepDetails] => report[1] !== null);
    return sent.length === 0 ? { kind: 'none' } : { kind: 'tell', reports: sent };
  };
  if (what < 0.5 && sending.length === 0) return { kind: 'none' };
  if (what < 0.26) {
    const id = oneOf(rand, sending);
    return tell([[id, senders.personActs(id, kindOf(id), rand)]]);
  }
  if (what < 0.32) {
    const first = oneOf(rand, sending);
    const firstReport = senders.personActs(first, kindOf(first), rand);
    const second = oneOf(rand, sending.length > 1 ? sending.filter((id) => id !== first) : sending);
    return tell([[first, firstReport], [second, senders.personActs(second, kindOf(second), rand)]]);
  }
  if (what < 0.39) {
    const id = oneOf(rand, sending);
    return tell([[id, senders.pickedAgain(id, kindOf(id))]]);
  }
  if (what < 0.45) {
    const charts = sending.filter((id) => kindOf(id) === 'vega');
    if (charts.length === 0) return { kind: 'none' };
    const id = oneOf(rand, charts);
    return { kind: 'run', id, reports: senders.chartRuns(id, rand) };
  }
  if (what < 0.5) {
    const maps = sending.filter((id) => kindOf(id) === 'autk');
    if (maps.length === 0) return { kind: 'none' };
    const id = oneOf(rand, maps);
    return tell([[id, senders.autkRedrawn(id)]]);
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

/** Whether the view of the key *view* has an id, so a dot, and is kept when a report leaves it out. */
const hasDot = (view: string): boolean => view.startsWith('autk_selection@');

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

/** What a selection gives a node: into the whole node or one of its views, the selects that went, and the routes straight from its node that gave them. */
type Reached = { to: string; toView: string | null; details: SweepDetails; straight: Route[] };

/** Where *sender*'s selection goes over *routes*, each route out of it carrying what *carried* gives for the view it leaves: its own walk, with the routing's stops. */
function walk(
  sender: string,
  carried: (fromView: string | null) => SweepDetails | null,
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
    const went = carried(route.fromView);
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

/** What the oracle holds of one view of a node's selection: its selects as last told, what they hold (`heldOf`), its time, and the time it had when a draw emptied it. */
type Told = { selects: Array<[string, SweepSelect]>; held: string; at: number; cleared?: number };

/** What a view's *selects* hold, as its time compares them: each select that picks something, by its key, as told but for its priority and its put-back mark; nothing (`''`) when none picks anything, whatever their types. */
function heldOf(selects: Array<[string, SweepSelect]>): string {
  if (!selects.some(([, select]) => isActiveSelect(select))) return '';
  return JSON.stringify(selects.map(([key, select]) => {
    if (!isActiveSelect(select)) return [key, null];
    const held: SweepSelect = { ...select };
    delete held.priority;
    delete held.drawnAgain;
    return [key, held];
  }));
}

/** Whether one of *selects* was made now: sent at priority 1 and not put back by a draw. */
const madeNow = (selects: Array<[string, SweepSelect]>): boolean =>
  selects.some(([, select]) => select.priority === 1 && select.drawnAgain !== true);

/** What a target lights by the rule: the newest selection that reaches it, with its time. */
export type SweepChosen = { delivery: SweepDelivery; time: number };

/** By node, then by view (`''` for a node of one view): what it lights, none when no selection does. */
export type SweepLit = Map<string, Map<string, SweepChosen | null>>;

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
    // A view with a dot the report leaves out, as an Autark node's redraw forgot it, keeps what it last held.
    for (const [view, told] of before) {
      if (hasDot(view) && !byView.has(view)) after.set(view, told);
    }
    const changed: Array<[string, Array<[string, SweepSelect]>]> = [];
    for (const [view, selects] of byView) {
      const was = before.get(view);
      const held = heldOf(selects);
      if (madeNow(selects)) changed.push([view, selects]);
      else if (was !== undefined && was.held === held) after.set(view, { ...was, selects });
      else if (was?.cleared !== undefined && selects.some(([, select]) => select.drawnAgain === true)) {
        after.set(view, { selects, held, at: was.cleared, cleared: was.cleared });
      } else changed.push([view, selects]);
    }
    // The view whose select was made now changes last.
    changed.sort((a, b) => Number(madeNow(a[1])) - Number(madeNow(b[1])));
    for (const [view, selects] of changed) {
      const was = before.get(view);
      const held = heldOf(selects);
      const cleared = was !== undefined && was.held !== '' && held === '' ? was.at : was?.cleared;
      this.clock += 1;
      after.set(view, { selects, held, at: this.clock, ...(cleared === undefined ? {} : { cleared }) });
    }
    this.told.set(sender, after);
    this.latest.set(sender, details);
  }

  /** The selects of *sender*'s views with a dot that its latest report left out, as it last told them; none when it left none out. */
  keptOf(sender: string): SweepDetails | undefined {
    const latest = this.latest.get(sender) ?? {};
    const kept: SweepDetails = {};
    for (const [view, told] of this.told.get(sender) ?? []) {
      if (!hasDot(view) || view in latest) continue;
      for (const [key, select] of told.selects) kept[key] = select;
    }
    return Object.keys(kept).length > 0 ? kept : undefined;
  }

  /** What a route out of *sender*'s view *fromView* carries of *details*, its latest report: every select out of its own dot (null), else that view's select as sent, or as last told when the report left it out, at priority 1; nothing when the view holds none. */
  carriedOut(sender: string, details: SweepDetails, fromView: string | null): SweepDetails | null {
    if (fromView === null) return details;
    const key = `autk_selection@${fromView}`;
    const select = details[key] ?? this.keptOf(sender)?.[key];
    return select === undefined ? null : { [key]: { ...select, priority: 1 } };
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
   * selection that reaches it, with its time, none when none does. A node of
   * one view takes a selection into any of its dots; a node of several views
   * takes one into its own dot in every view, and one into a view's dot in
   * that view alone, so a view with no dot only what reaches the whole node.
   * *ties*, when given, gets each view two selections of one time but of
   * other rows reach: none should.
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
    const reaching = new Map<string, SweepChosen[]>();
    for (const [sender, details] of this.latest) {
      for (const reached of walk(sender, (fromView) => this.carriedOut(sender, details, fromView), routes, isPool, passesOn)) {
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
      const byView = new Map<string, SweepChosen | null>();
      for (const view of views) {
        let newest: SweepChosen | undefined;
        for (const candidate of reaching.get(JSON.stringify([id, view])) ?? []) {
          if (newest !== undefined && candidate.time === newest.time
            && litRowsOf(candidate.delivery.details) !== litRowsOf(newest.delivery.details)) {
            ties?.push(JSON.stringify({ id, view, newest, candidate }));
          }
          if (newest === undefined || candidate.time > newest.time) newest = candidate;
        }
        byView.set(view, newest ?? null);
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
