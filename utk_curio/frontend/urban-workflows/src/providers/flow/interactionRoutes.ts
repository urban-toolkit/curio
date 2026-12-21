/**
 * Where an interaction edge carries a selection (contracts/interactionEdges).
 *
 * An interaction edge carries selections both ways, so it is two routes: out
 * of the node at one end, into the node at the other. The handle at each end
 * says how much. A node's own handle (`in/out`) sends every view's selects,
 * and delivers to the whole node. A view's handle (`in/out@<id>`) sends that
 * view's selection alone (utils/autkSelects `selectsOfView`), and delivers to
 * that view alone, which the delivery names (`toView`), so the node lights it
 * there (adapters/node/autkGrammarBehavior). An edge saved before views had
 * dots joins two nodes' own handles, and carries what it always did.
 *
 * A selection goes on along a chain of nodes that use the selections they
 * receive and are no Data Pools (`chainedDeliveries`): what one such node
 * receives over a route goes on over its routes, still the selection of the
 * node it was made in. What a route straight from that node gives is its
 * first hop, and the rest is along the chain.
 *
 * A view lights the newest selection that reaches it (`resolveDeliveries`):
 * each node's report is stamped, view by view (`stampReport`), and every
 * node that is no pool holds, for the whole node or for each of its views,
 * the newest of what reaches it. A selection made or cleared in a view
 * replaces what the views linked straight to it lit, view by view; further
 * along a chain, a cleared selection or a redraw takes back only its own, and
 * the view falls back to what still reaches it. A pick or a clear a person
 * makes is a new selection, made again or not; a redraw with no selection of
 * its own, a selection put back after a run, and a view's selection sent
 * again beside another view's pick are not. A view an Autark node's redraw
 * forgot keeps what it last held (`keptSelects`).
 */
import { interactionHandleView, isInteractionEdge, type EdgeLike } from '../../contracts/interactionEdges';
import { autkSelectionView, isAutkSelectionKey, selectsOfView } from '../../utils/autkSelects';
import { DRAWN_AGAIN } from '../../utils/references/selectionTags';
import { isActiveSelect } from '../../utils/selectionMatch';
import type { IInteraction, SelectStamp } from './flowTypes';

/** One way an interaction edge carries selections: out of a node, or one of its views, into a node, or one of its views. */
export type InteractionRoute = { from: string; fromView: string | null; to: string; toView: string | null };

type RoutedEdge = EdgeLike & { source?: unknown; target?: unknown };

/** The two routes of the interaction edge *edge*: source to target, and target to source. */
export function routesOfEdge(edge: RoutedEdge): [InteractionRoute, InteractionRoute] {
  const source = String(edge.source);
  const target = String(edge.target);
  const sourceView = interactionHandleView(edge.sourceHandle);
  const targetView = interactionHandleView(edge.targetHandle);
  return [
    { from: source, fromView: sourceView, to: target, toView: targetView },
    { from: target, fromView: targetView, to: source, toView: sourceView },
  ];
}

/** A key that is the same for two routes between the same ends and views. */
export function routeKey(route: InteractionRoute): string {
  return JSON.stringify([route.from, route.fromView, route.to, route.toView]);
}

/** Every route of the interaction edges among *edges*, each once, by its key, in the edges' order. */
export function interactionRoutes(edges: readonly RoutedEdge[]): Map<string, InteractionRoute> {
  const routes = new Map<string, InteractionRoute>();
  for (const edge of edges) {
    if (!isInteractionEdge(edge)) continue;
    for (const route of routesOfEdge(edge)) {
      const key = routeKey(route);
      if (!routes.has(key)) routes.set(key, route);
    }
  }
  return routes;
}

/** Whether two deliveries are the same: from one node, to one view (or the whole node), of the same selects. */
export function sameDelivery(a: unknown, b: unknown): boolean {
  const x = a as IInteraction | undefined;
  const y = b as IInteraction | undefined;
  if (!x || !y) return false;
  return x.nodeId === y.nodeId
    && (x.toView ?? null) === (y.toView ?? null)
    && JSON.stringify(x.details) === JSON.stringify(y.details);
}

/**
 * What the node *sender*'s selection *details* gives a node over *routes*,
 * each out of *sender* into that node: for each route, the selects it carries
 * (every one out of the sender's own handle, one view's out of that view's),
 * named with the view each came from and the view each goes to. Out of a
 * node's own handle the details go as they were sent, as before; out of a view
 * that sent no select, the select the sender keeps of it (*kept*,
 * `keptSelects`), else nothing. Two routes that give the same selects to the
 * same view give them once.
 */
export function deliveriesOver(
  sender: string,
  details: unknown,
  routes: readonly InteractionRoute[],
  kept?: Record<string, unknown>,
): IInteraction[] {
  const out: IInteraction[] = [];
  const ofViews = kept === undefined ? details : { ...kept, ...(details as object) };
  for (const route of routes) {
    if (details === undefined || details === null) continue;
    const carried = route.fromView === null ? details : selectsOfView(ofViews, route.fromView);
    if (route.fromView !== null && Object.keys(carried as object).length === 0) continue;
    const delivery: IInteraction = {
      nodeId: sender,
      details: carried,
      priority: 1,
      ...(route.fromView === null ? {} : { fromView: route.fromView }),
      ...(route.toView === null ? {} : { toView: route.toView }),
    };
    if (out.some((made) => sameDelivery(made, delivery))) continue;
    out.push(delivery);
  }
  return out;
}

/**
 * What the node *sender*'s selection *details* gives each node over *routes*,
 * by receiver, in the order the selection reaches them.
 *
 * First one hop, over each route out of *sender*, as `deliveriesOver` gives
 * it: a pool takes the selection too, and a pool (*isPool*) sends none, to a
 * pool or to any other node. Then a chain: from each node it reached that is
 * no pool and passes a selection on (*passesOn*), the selection goes on over
 * that node's routes into nodes that are no pools. A node that passes none
 * on, such as a Simple View, which shows no selection it receives
 * (registry/interactionRoles `showsReceivedSelections`), still takes what
 * reaches it, and the chain goes on from no such node; its own selection
 * goes over its routes as any sender's does. The selection goes on as
 * *sender*'s, with the details and `fromView` its first route gave it, and
 * each delivery names the view its own route goes to (`toView`). A route out
 * of a node carries it on when the route leaves the node's own handle, when
 * the delivery reached the whole node, or when the route leaves the very view
 * the delivery reached: a delivery into one view of a node of several goes on
 * out of that view's handle and the node's own, not out of another view's. It
 * never goes straight back over the edge it came by, nor into *sender*, and a
 * node gets each delivery once, to the whole node or to each of its views, so
 * a cycle ends.
 *
 * *firstHop*, when given, gets every node a route straight out of *sender*
 * gives a delivery to, each pool the selection reaches among them: the first
 * hop. A node the selection reaches only along the chain is not added, nor
 * one whose route out of *sender* carries nothing, as a view's route does
 * while that view holds no select. *firstHops*, when given, gets each of
 * those deliveries, as the map holds them, with the routes straight from
 * *sender* that gave it: a node a route straight from *sender* reaches in one
 * view can still be reached along the chain in another, and that delivery is
 * not added. *kept*, when given, holds the selects *sender* keeps of the
 * views *details* leaves out (`keptSelects`), which a route out of such a
 * view carries (`deliveriesOver`).
 */
export function chainedDeliveries(
  sender: string,
  details: unknown,
  routes: Iterable<InteractionRoute>,
  isPool: (node: string) => boolean,
  passesOn: (node: string) => boolean,
  firstHop?: Set<string>,
  firstHops?: Map<IInteraction, InteractionRoute[]>,
  kept?: Record<string, unknown>,
): Map<string, IInteraction[]> {
  const given = new Map<string, IInteraction[]>();
  if (isPool(sender)) return given;
  const outOf = new Map<string, InteractionRoute[]>();
  for (const route of routes) {
    const out = outOf.get(route.from);
    if (out) out.push(route);
    else outOf.set(route.from, [route]);
  }
  // The delivery *receiver* holds: *delivery*, or the same one it got before.
  const give = (receiver: string, delivery: IInteraction): IInteraction => {
    const held = given.get(receiver);
    if (!held) {
      given.set(receiver, [delivery]);
      return delivery;
    }
    const same = held.find((made) => sameDelivery(made, delivery));
    if (same) return same;
    held.push(delivery);
    return delivery;
  };
  // Each step of the chain: a delivery and the route it came by. A route is
  // taken once with each of the selects the first routes gave, which the
  // view they came from names. No step starts at a node that passes nothing on.
  const steps: Array<{ came: InteractionRoute; delivery: IInteraction }> = [];
  const taken = new Set<string>();
  const step = (came: InteractionRoute, delivery: IInteraction) => {
    if (!passesOn(came.to)) return;
    const key = JSON.stringify([delivery.fromView ?? null, routeKey(came)]);
    if (taken.has(key)) return;
    taken.add(key);
    steps.push({ came, delivery });
  };
  for (const route of outOf.get(sender) ?? []) {
    for (const delivery of deliveriesOver(sender, details, [route], kept)) {
      const held = give(route.to, delivery);
      firstHops?.set(held, [...(firstHops.get(held) ?? []), route]);
      firstHop?.add(route.to);
      if (route.to !== sender && !isPool(route.to)) step(route, delivery);
    }
  }
  for (let next = 0; next < steps.length; next++) {
    const { came, delivery } = steps[next];
    for (const route of outOf.get(came.to) ?? []) {
      if (route.to === sender || isPool(route.to)) continue;
      const back = route.to === came.from && route.fromView === came.toView && route.toView === came.fromView;
      if (back) continue;
      if (route.fromView !== null && came.toView !== null && route.fromView !== came.toView) continue;
      const passed: IInteraction = {
        nodeId: sender,
        details: delivery.details,
        priority: 1,
        ...(delivery.fromView === undefined ? {} : { fromView: delivery.fromView }),
        ...(route.toView === null ? {} : { toView: route.toView }),
      };
      give(route.to, passed);
      step(route, passed);
    }
  }
  return given;
}

/**
 * The view of its node a select is a selection of, by the select's key: an
 * Autark view's select is that view's own (utils/autkSelects), and every
 * other select of a node, each of a Vega-Lite chart's params among them, is
 * the selection of the node's one view (`''`).
 */
export function selectView(key: string): string {
  return isAutkSelectionKey(key) ? key : '';
}

/** The selects of *details*, each with its key, in their order. */
function selectsIn(details: unknown): Array<[string, any]> {
  return details && typeof details === 'object' ? Object.entries(details as Record<string, any>) : [];
}

/** The selects of *details* of the view *view* (`selectView`), each with its key, in their order. */
function viewSelects(details: unknown, view: string): Array<[string, any]> {
  return selectsIn(details).filter(([key]) => selectView(key) === view);
}

/** The key of the select of *details* a view lights: the last at priority 1, as utils/selectionMatch `resolveIndices` takes it. */
function litKey(details: unknown): string | undefined {
  let lit: string | undefined;
  for (const [key, select] of selectsIn(details)) {
    if (select?.priority === 1) lit = key;
  }
  return lit;
}

/** Whether a delivery of *details* lights something: whether the select a view lights of it picks something. */
export function lightsSomething(details: unknown): boolean {
  const key = litKey(details);
  return key !== undefined && isActiveSelect((details as Record<string, any>)[key]);
}

/**
 * The stamp of a delivery of *details* that a report stamped *stamps* gave:
 * the stamp of the view whose select a view lights of it, else the newest of
 * its views'; 0, older than any stamp, when none has one.
 */
export function deliveryStamp(details: unknown, stamps: Record<string, SelectStamp> | undefined): number {
  const lit = litKey(details);
  if (lit !== undefined) return stamps?.[selectView(lit)]?.at ?? 0;
  let newest = 0;
  for (const [key] of selectsIn(details)) newest = Math.max(newest, stamps?.[selectView(key)]?.at ?? 0);
  return newest;
}

/** The newest stamp given by the time of *reports*, 0 before any. */
export function newestStamp(reports: readonly IInteraction[]): number {
  let newest = 0;
  for (const report of reports) {
    newest = Math.max(newest, report.newest ?? 0);
    for (const stamp of Object.values(report.stamps ?? {})) newest = Math.max(newest, stamp.at, stamp.cleared ?? 0);
  }
  return newest;
}

/** Whether one of *selects* picks something. */
function picks(selects: Array<[string, any]>): boolean {
  return selects.some(([, select]) => isActiveSelect(select));
}

/**
 * What *selects* hold, as a stamp compares them: each select but its priority
 * and its put-back mark. A select that picks nothing holds what any other
 * that picks nothing holds, whatever its type, so a chart's click between its
 * marks (`{POINT, []}`, hook/useVega) and its compile's empty select
 * (`{UNDETERMINED, []}`) hold the same, and so do the selects of two views
 * that pick nothing at all.
 */
function heldText(selects: Array<[string, any]>): string {
  if (!picks(selects)) return '';
  return JSON.stringify(selects.map(([key, select]) => {
    if (!isActiveSelect(select)) return [key, null];
    const held = { ...select };
    delete held.priority;
    delete held[DRAWN_AGAIN];
    return [key, held];
  }));
}

/**
 * Whether the view *view* of *details*, a node's report as the node sent it,
 * holds the select made now: one sent at priority 1 with no put-back mark, a
 * person's pick or clear (a chart's click, hook/useVega; an Autark view's
 * pick, adapters/node/autkGrammarBehavior; a Map Editor node's pick), or a
 * redraw's or an agent's change of a view.
 */
function madeNow(details: unknown, view: string): boolean {
  return viewSelects(details, view).some(([, select]) => select?.priority === 1 && select?.[DRAWN_AGAIN] !== true);
}

/**
 * The stamps of *details*, a node's report as the node sent it, by view
 * (`selectView`), from the node's last report (*previous*, with the selects
 * it kept), the newest stamp the flow holds (*newest*) and the selects the
 * node keeps now (*kept*, `keptSelects`):
 * - a view whose select was made now (`madeNow`) takes the next stamp,
 *   whatever it holds: a pick or a clear a person makes again is a new
 *   selection;
 * - every other view whose selects hold what they held (`heldText`) keeps its
 *   stamp: a chart drawn again with no selection of its own (a compile sends
 *   its selects with no priority, hook/useVega), and a view's select an
 *   Autark node sends again at priority 0 beside another view's pick, are no
 *   new selection;
 * - a view whose selects a chart puts back after a run (#884, marked
 *   `drawnAgain`, utils/references/selectionTags) takes the stamp it had
 *   before a draw emptied it, so it is no new selection either; with none, it
 *   is the first the flow holds of it, and new;
 * - every other view whose selects changed takes the next stamp, the one
 *   made now last, and one that picked something and no longer does keeps
 *   the stamp it had then (`cleared`);
 * - a view the node keeps the select of keeps its stamp.
 */
export function stampReport(
  details: unknown,
  previous: Pick<IInteraction, 'details' | 'stamps' | 'kept'> | undefined,
  newest: number,
  kept?: Record<string, unknown>,
): Record<string, SelectStamp> {
  const stamps: Record<string, SelectStamp> = {};
  for (const key of Object.keys(kept ?? {})) {
    const before = previous?.stamps?.[selectView(key)];
    if (before !== undefined) stamps[selectView(key)] = before;
  }
  // What the node told last of each view, a view it kept among them.
  const told = { ...(previous?.kept ?? {}), ...(previous?.details ?? {}) };
  const changed: string[] = [];
  for (const view of new Set(selectsIn(details).map(([key]) => selectView(key)))) {
    const before = previous?.stamps?.[view];
    const putBackAt = before?.cleared;
    const selects = viewSelects(details, view);
    if (madeNow(details, view)) {
      changed.push(view);
    } else if (before !== undefined && heldText(selects) === heldText(viewSelects(told, view))) {
      stamps[view] = before;
    } else if (putBackAt !== undefined && selects.some(([, select]) => select?.[DRAWN_AGAIN] === true)) {
      stamps[view] = { at: putBackAt, cleared: putBackAt };
    } else {
      changed.push(view);
    }
  }
  changed.sort((a, b) => Number(madeNow(details, a)) - Number(madeNow(details, b)));
  let next = newest;
  for (const view of changed) {
    const before = previous?.stamps?.[view];
    const emptied = picks(viewSelects(told, view)) && !picks(viewSelects(details, view));
    const cleared = before !== undefined && emptied ? before.at : before?.cleared;
    next += 1;
    stamps[view] = cleared === undefined ? { at: next } : { at: next, cleared };
  }
  return stamps;
}

/**
 * The selects an Autark node of several views keeps of the views its report
 * *details* leaves out: the select of each view with an `id` that its last
 * report (*previous*, with the selects that kept) held, as last told, while
 * the node's document has that view (*dots*, its views' ids,
 * utils/autkDocumentViews `viewDotIds`; null when the document does not read,
 * which drops none). A redraw sends every view that held a selection empty
 * and forgets it (adapters/node/autkGrammarBehavior), so the node's later
 * reports leave it out: the view keeps that empty select and its stamp
 * (`stampReport`), and a route out of its dot still carries it
 * (`deliveriesOver`), so what it lit stays dark. Only `resolveDeliveries`
 * reads what a report keeps: a pool sees the report as sent. A view with no
 * `id` has no dot, so no route needs what it held, and none is kept.
 * Undefined when the node keeps none.
 */
export function keptSelects(
  details: unknown,
  previous: Pick<IInteraction, 'details' | 'kept'> | undefined,
  dots: readonly string[] | null,
): Record<string, unknown> | undefined {
  const sent = new Set(selectsIn(details).map(([key]) => key));
  const kept: Record<string, unknown> = {};
  for (const [key, select] of [...selectsIn(previous?.kept), ...selectsIn(previous?.details)]) {
    const view = autkSelectionView(key);
    if (view === null || sent.has(key) || (dots !== null && !dots.includes(view))) continue;
    kept[key] = select;
  }
  return Object.keys(kept).length > 0 ? kept : undefined;
}

/** What *kept*, the selects a report keeps, holds of the views *dots* names; all of it when *dots* names none, as for a document that does not read. */
function keptOn(kept: Record<string, unknown> | undefined, dots: readonly string[]): Record<string, unknown> | undefined {
  if (kept === undefined || dots.length === 0) return kept;
  const on = Object.entries(kept).filter(([key]) => dots.includes(autkSelectionView(key) ?? ''));
  return on.length > 0 ? Object.fromEntries(on) : undefined;
}

/** A delivery a target can light, with its stamp. */
type Candidate = { delivery: IInteraction; stamp: number };

/** What a node holds of the selections: its deliveries, each with the stamp it was chosen by (`resolveDeliveries`). */
export type HeldDeliveries = { deliveries: IInteraction[]; stamps: number[] };

/** The newest of *candidates*, the first of those of one stamp; none when there are none. */
function newestOf(candidates: readonly Candidate[]): Candidate | undefined {
  let newest: Candidate | undefined;
  for (const candidate of candidates) {
    if (newest === undefined || candidate.stamp > newest.stamp) newest = candidate;
  }
  return newest;
}

/**
 * What each node that is no pool holds of the selections, from every node's
 * latest report (*reports*, each with its `stamps` and the selects it keeps,
 * `kept`) over *routes*: by node, its deliveries, each with the stamp it was
 * chosen by, which tell a selection made again from the one before
 * (providers/flow/useInteractions).
 *
 * A target is the whole node, or each view of a node of several views: those
 * *viewsOf* gives (an Autark node's dots, read from its document) and each a
 * delivery names (`toView`). Its candidates are every delivery a route
 * straight from a report's node gives it (`chainedDeliveries`' first hop) and
 * every delivery along a chain that lights something (`lightsSomething`), and
 * it holds the newest (`deliveryStamp`). A route out of a view the report
 * leaves out carries the select its node keeps of that view, while the node's
 * document has it (`keptSelects`). One straight from its node that lights
 * nothing is a candidate over a route that was there when the node told it
 * (*routeStamp*, the newest stamp given when the route came, against the
 * delivery's): it darkens what it reached then, as on main, and a route drawn
 * since hands on no selection that picks nothing. A delivery to the whole
 * node counts for each of its views, before a view's own of the same stamp.
 * When it is the newest for every view, the node holds it once, to the whole
 * node, as a node of one view does. Else each view holds its newest as its
 * own, the oldest first, a delivery to the whole node named as that view's
 * (`toView`), and the node also holds the newest delivery to the whole node,
 * an empty one included, once and first, for its views with no dot: a view
 * lights the deliveries for it alone when it has any, else those for the
 * whole node (adapters/node/autkViews `receivedByView`).
 */
export function resolveDeliveries(
  reports: readonly IInteraction[],
  routes: readonly InteractionRoute[],
  isPool: (node: string) => boolean,
  passesOn: (node: string) => boolean,
  viewsOf: (node: string) => readonly string[],
  routeStamp: (route: InteractionRoute) => number,
): Map<string, HeldDeliveries> {
  const reaching = new Map<string, Candidate[]>();
  for (const report of reports) {
    const firstHops = new Map<IInteraction, InteractionRoute[]>();
    const kept = keptOn(report.kept, viewsOf(report.nodeId));
    const given = chainedDeliveries(report.nodeId, report.details, routes, isPool, passesOn, undefined, firstHops, kept);
    for (const [receiver, deliveries] of given) {
      if (isPool(receiver)) continue;
      const candidates = reaching.get(receiver) ?? [];
      for (const delivery of deliveries) {
        const stamp = deliveryStamp(delivery.details, report.stamps);
        if (lightsSomething(delivery.details) || (firstHops.get(delivery) ?? []).some((route) => routeStamp(route) < stamp)) {
          candidates.push({ delivery, stamp });
        }
      }
      reaching.set(receiver, candidates);
    }
  }
  const held = new Map<string, HeldDeliveries>();
  for (const [receiver, candidates] of reaching) {
    const whole = newestOf(candidates.filter(({ delivery }) => delivery.toView === undefined));
    const views = [...new Set([
      ...viewsOf(receiver),
      ...candidates.flatMap(({ delivery }) => (delivery.toView === undefined ? [] : [delivery.toView])),
    ])];
    const newest = views.map((view) => ({
      view,
      chosen: newestOf([...(whole ? [whole] : []), ...candidates.filter(({ delivery }) => delivery.toView === view)]),
    }));
    if (newest.every(({ chosen }) => chosen === whole)) {
      held.set(receiver, whole ? { deliveries: [whole.delivery], stamps: [whole.stamp] } : { deliveries: [], stamps: [] });
      continue;
    }
    const each = newest.flatMap(({ view, chosen }) => (chosen === undefined ? [] : [{
      stamp: chosen.stamp,
      delivery: chosen === whole ? { ...chosen.delivery, toView: view } : chosen.delivery,
    }]));
    each.sort((a, b) => a.stamp - b.stamp);
    const all = whole ? [whole, ...each] : each;
    held.set(receiver, { deliveries: all.map(({ delivery }) => delivery), stamps: all.map(({ stamp }) => stamp) });
  }
  return held;
}
