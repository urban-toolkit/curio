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
 */
import { NodeType } from '../../constants';
import { interactionHandleView, isInteractionEdge, type EdgeLike } from '../../contracts/interactionEdges';
import { byAutkLayer, newestAutkSelect, selectsOfView } from '../../utils/autkSelects';
import { holdsSelection, isForOthers, selectsNow } from '../../utils/references/selectionTags';
import type { IInteraction } from './flowTypes';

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

/**
 * The routes that hand a view its own selection back, by their keys, as if one
 * more view linked to it told it: one for each view *takesItsOwn* names that an
 * interaction edge joins to another view. None for a view fed by a Data Pool
 * that an interaction edge reaches: its rows come with the pool's marks, its
 * own selection's among them.
 */
export function ownRoutes(
  edges: readonly RoutedEdge[],
  isPool: (id: string) => boolean,
  takesItsOwn: (id: string) => boolean,
): Map<string, InteractionRoute> {
  // Each edge is a route each way, so each end is the `from` of one.
  const routes = [...interactionRoutes(edges).values()];
  const marking = new Set(routes.map(({ from }) => from).filter(isPool));
  const marked = new Set(
    edges.filter((edge) => !isInteractionEdge(edge) && marking.has(String(edge.source))).map(({ target }) => String(target)),
  );
  return new Map(routes
    .filter(({ from, to }) => !isPool(to) && !marked.has(from) && takesItsOwn(from))
    .map(({ from }) => ({ from, fromView: null, to: from, toView: null }))
    .map((own) => [routeKey(own), own]));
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
 * that sent no select, nothing. Two routes that give the same selects to the
 * same view give them once. What holds the select made last goes last: each is
 * at priority 1, and a receiver reads the last.
 */
export function deliveriesOver(sender: string, details: unknown, routes: readonly InteractionRoute[]): IInteraction[] {
  const out: IInteraction[] = [];
  for (const route of routes) {
    if (details === undefined || details === null) continue;
    const carried = route.fromView === null ? details : selectsOfView(details, route.fromView);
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
  const holdsNewest = ({ details: carried }: IInteraction) =>
    Object.keys(carried).some((select) => (details as Record<string, any>)[select]?.priority === 1);
  return out.sort((a, b) => Number(holdsNewest(a)) - Number(holdsNewest(b)));
}

/**
 * Whether *held*, the newest selection a node received, stays its newest when
 * *given* reaches it: *given* is what another view told by itself, and *held*
 * selects something, or is a person's, one that clears a selection included.
 */
export function staysNewest(held: IInteraction | undefined, given: IInteraction): boolean {
  return held !== undefined && given.byItself === true && held.nodeId !== given.nodeId
    && (!held.byItself || holdsSelection(held.details));
}

/**
 * What the view *receiver*, which holds *held*, holds once *given*, one view's
 * deliveries, reach it: them, or still *held* (`staysNewest`). Its own
 * selection cleared takes no other view's off it, and another view's cleared
 * takes off none made in it. One it leaves to the others brings it only what
 * became of its own that it shows: a double click takes off a zoom and a pick.
 */
export function received(held: IInteraction[], given: IInteraction[], receiver: string): IInteraction[] {
  const [shown, told] = [held[held.length - 1], given[given.length - 1]];
  if (told === undefined) return held;
  const showsOwn = shown?.nodeId === receiver;
  if (told.nodeId === receiver && isForOthers(told.details)) {
    const select = Object.keys(showsOwn ? shown.details : {}).find((name) => shown.details[name].priority === 1);
    const now = select === undefined ? undefined : told.details[select];
    if (now === undefined || now.data === shown.details[select!].data) return held;
    return [{ ...told, details: { [select!]: { ...now, priority: 1 } } }];
  }
  const clearsNoneOfThese = !selectsNow(told.details) && told.nodeId !== shown?.nodeId
    && (told.nodeId === receiver || (showsOwn && selectsNow(shown.details)));
  return clearsNoneOfThese || given.every((delivery) => held.some((entry) => staysNewest(entry, delivery))) ? held : given;
}

/** Whether *told* is a Map Editor node's own pick, or that it picks nothing any more. */
const isEditorsPick = ({ details }: IInteraction): boolean => newestAutkSelect(details)?.source === NodeType.EDIT_FEATURES;

/**
 * What the Autark node *receiver* holds once *given*, one view's deliveries,
 * reach it: as any view (`received`), but a Map Editor node's own pick takes
 * the place of what was held only on the tables it is made on. That goes
 * before the pick, with those tables (`exceptOn`), and is what its view selects
 * now: what the view then tells by itself, as a chart drawn again tells that it
 * lost its brush, takes the place of what it told before.
 */
export function receivedByMap(held: IInteraction[], given: IInteraction[], receiver: string): IInteraction[] {
  const newest = held.filter((entry) => entry.exceptOn === undefined);
  const next = received(newest, given, receiver);
  if (next === newest) {
    const sender = given[given.length - 1]?.nodeId;
    const exceptOn = held.find((entry) => entry.nodeId === sender)?.exceptOn;
    return exceptOn === undefined ? held
      : [...given.map((delivery) => ({ ...delivery, exceptOn })), ...held.filter((entry) => entry.nodeId !== sender)];
  }
  if (!given.every(isEditorsPick)) return next;
  const pickedOn = byAutkLayer(given).filter(({ selection }) => holdsSelection(selection.details)).map(({ layer }) => layer);
  const before = held.filter((entry) => !isEditorsPick(entry))
    .map((entry) => ({ ...entry, exceptOn: [...new Set([...(entry.exceptOn ?? []), ...pickedOn])] }));
  return [...before, ...next];
}

/**
 * Orders the deliveries that reach a node in one moment, whichever view was
 * drawn first: what the views of the selections *held*, newest last, told by
 * themselves goes before the rest, the newest's first. A view that lost the
 * selection the node shows then says so before another gives one it put back.
 */
export function byNewestHeld(held: readonly IInteraction[]): (a?: IInteraction, b?: IInteraction) => number {
  const senders = held.map(({ nodeId }) => nodeId);
  const place = (given?: IInteraction) => (given?.byItself ? senders.lastIndexOf(given.nodeId) : -1);
  return (a, b) => place(b) - place(a);
}
