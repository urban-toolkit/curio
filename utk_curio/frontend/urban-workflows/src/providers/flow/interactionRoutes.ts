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
import { interactionHandleView, isInteractionEdge, type EdgeLike } from '../../contracts/interactionEdges';
import { VisInteractionType } from '../../constants';
import { selectsOfView } from '../../utils/autkSelects';
import { isAgentReport } from '../../utils/references/agentSelections';
import { isDrawnAgainReport } from '../../utils/references/selectionTags';
import { isActiveSelect } from '../../utils/selectionMatch';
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
 * What the view *sender*'s selection *details* gives the views further along
 * a chain of interaction edges, by view: those no edge of *sender*'s brings
 * it to.
 *
 * From each node a route straight from *sender* reaches (`deliveriesOver`),
 * the selection goes on over that node's routes when it passes selections on
 * (*passesOn*: a chart or a map), and so from node to node. It is still
 * *sender*'s, with the details and `fromView` its first route gave it, and
 * each delivery names the view its own route goes to (`toView`). A delivery
 * into one view of a node of several goes on out of that view's handle and
 * out of the node's own, never out of another view's.
 *
 * A chain runs among views alone (*isView*): it starts at none that is not
 * one, and goes into no Data Pool and no Map Editor. A node a route straight
 * from *sender* gives something takes that, and nothing along a chain. Each
 * view gets a delivery once, so a cycle ends.
 */
export function deliveriesAlong(
  sender: string,
  details: unknown,
  routes: readonly InteractionRoute[],
  isView: (node: string) => boolean,
  passesOn: (node: string) => boolean,
): Map<string, IInteraction[]> {
  const given = new Map<string, IInteraction[]>();
  if (!isView(sender)) return given;
  const steps = routes.filter((route) => route.from === sender)
    .flatMap((came) => deliveriesOver(sender, details, [came]).map((delivery) => ({ came, delivery })));
  const near = new Set([sender, ...steps.map(({ came }) => came.to)]);
  // The list grows as the selection goes on, a step for each delivery it makes.
  for (const { came, delivery } of steps) {
    if (!passesOn(came.to)) continue;
    for (const route of routes) {
      if (route.from !== came.to || near.has(route.to) || !isView(route.to)) continue;
      if (came.toView !== null && route.fromView !== null && route.fromView !== came.toView) continue;
      const passed: IInteraction = {
        nodeId: sender,
        details: delivery.details,
        priority: 1,
        ...(delivery.fromView === undefined ? {} : { fromView: delivery.fromView }),
        ...(route.toView === null ? {} : { toView: route.toView }),
      };
      const held = given.get(route.to) ?? [];
      if (held.some((made) => sameDelivery(made, passed))) continue;
      given.set(route.to, [...held, passed]);
      steps.push({ came: route, delivery: passed });
    }
  }
  return given;
}

/** Whether *a* and *b*, the ends of a brush on one column, are the same but
 * for the rounding of a scale: each within a millionth of the brush's span. */
function sameEnds(a: unknown, b: unknown): boolean {
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
  const span = Math.abs(Number(a[a.length - 1]) - Number(a[0]));
  return a.every((end, i) => end === b[i] || Math.abs(Number(end) - Number(b[i])) <= span * 1e-6);
}

/** Whether *ends*, of a brush on one column, are an interval's: two numbers or times, no list of categories. */
function isInterval(ends: unknown): boolean {
  return Array.isArray(ends) && ends.length === 2 && ends.every((end) => typeof end !== 'string');
}

/**
 * Whether the report *details* tells a brush the node told already in
 * *before*, its report before that. Vega tells a chart's brush again when its
 * scale moves under it, as the chart is resized, gets new rows or draws only
 * the rows it receives: no new selection of a person's. On an axis of
 * categories it clears the brush instead, so categories told again are a
 * person's.
 */
export function isToldAgain(details: any, before: any): boolean {
  const [key, brush] = Object.entries<any>(details ?? {}).find(([, select]) => select?.priority === 1) ?? [];
  if (key === undefined || brush.type !== VisInteractionType.INTERVAL || !isActiveSelect(brush)) return false;
  const told = before?.[key];
  if (told?.type !== VisInteractionType.INTERVAL) return false;
  const columns = Object.keys(brush.data);
  return columns.length === Object.keys(told.data ?? {}).length
    && columns.some((column) => isInterval(brush.data[column]))
    && columns.every((column) => sameEnds(brush.data[column], told.data[column]));
}

/**
 * Whether *deliveries* of the report *details* carry the selection a person
 * just made: a select told now (at priority 1) that picks something, neither
 * an agent's nor one a chart put back after a run.
 */
export function carryPick(deliveries: readonly IInteraction[], details: any): boolean {
  if (isAgentReport(details) || isDrawnAgainReport(details)) return false;
  return deliveries.some((delivery) => Object.keys(delivery.details ?? {})
    .some((key) => details?.[key]?.priority === 1 && isActiveSelect(details[key])));
}
