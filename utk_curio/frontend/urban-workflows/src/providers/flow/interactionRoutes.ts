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
 * node it was made in. The nodes a route straight from that node reaches
 * are its first hop, and the others are along the chain: a report replaces
 * what the first hop held, and along the chain only its own node's earlier
 * selection (providers/flow/useInteractions).
 */
import { interactionHandleView, isInteractionEdge, type EdgeLike } from '../../contracts/interactionEdges';
import { selectsOfView } from '../../utils/autkSelects';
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
 * same view give them once.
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
 * while that view holds no select.
 */
export function chainedDeliveries(
  sender: string,
  details: unknown,
  routes: Iterable<InteractionRoute>,
  isPool: (node: string) => boolean,
  passesOn: (node: string) => boolean,
  firstHop?: Set<string>,
): Map<string, IInteraction[]> {
  const given = new Map<string, IInteraction[]>();
  if (isPool(sender)) return given;
  const outOf = new Map<string, InteractionRoute[]>();
  for (const route of routes) {
    const out = outOf.get(route.from);
    if (out) out.push(route);
    else outOf.set(route.from, [route]);
  }
  const give = (receiver: string, delivery: IInteraction) => {
    const held = given.get(receiver);
    if (!held) given.set(receiver, [delivery]);
    else if (!held.some((made) => sameDelivery(made, delivery))) held.push(delivery);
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
    for (const delivery of deliveriesOver(sender, details, [route])) {
      give(route.to, delivery);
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
