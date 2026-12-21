// Interactions between linked nodes, and propagations between Data Pools.
import React, { useCallback, useEffect, useRef } from "react";
import type { Edge, Node, ReactFlowInstance } from "reactflow";
import { NodeType } from "../../constants";
import { isInteractionEdge } from "../../contracts/interactionEdges";
import { showsReceivedSelections } from "../../registry/interactionRoles";
import { viewDotIds } from "../../utils/autkDocumentViews";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { isActiveSelect } from "../../utils/selectionMatch";
import { isEmptySpecBuffer } from "../../utils/starterSpec";
import type { IInteraction, IPropagation } from "./flowTypes";
import {
    chainedDeliveries, interactionRoutes, keptSelects, newestStamp, resolveDeliveries, routeKey, sameDelivery, stampReport,
    type HeldDeliveries, type InteractionRoute,
} from "./interactionRoutes";

/** Whether *interaction* holds a selection that picks something. */
function holdsSelection(interaction: IInteraction | undefined): boolean {
    return Object.values(interaction?.details ?? {}).some((detail: any) => isActiveSelect(detail));
}

/** The ids of the Data Pools among *nodes*. */
function poolsAmong(nodes: readonly Node[]): Set<string> {
    return new Set(nodes.filter((node) => getUnversionedFlowNodeType(node) == NodeType.DATA_POOL).map((node) => node.id));
}

/** The ids of the nodes among *nodes* that show no selection they receive,
 * such as a Simple View, each node's type read as the canvas reads it to
 * refuse an interaction edge that carries nothing (useConnect,
 * registry/interactionRoles `showsReceivedSelections`): a chain stops at each. */
function stopsAmong(nodes: readonly Node[]): Set<string> {
    return new Set(nodes.filter((node) => !showsReceivedSelections(getUnversionedFlowNodeType(node))).map((node) => node.id));
}

/** Whether a selection goes on along a chain from the node *id*: one on the
 * canvas (*nodes*) that is no stop (`stopsAmong`). A node gone from it, whose
 * edges a later render takes, passes nothing on. */
function passesOnAmong(nodes: readonly Node[]): (id: string) => boolean {
    const stops = stopsAmong(nodes);
    const here = new Set(nodes.map((node) => node.id));
    return (id) => here.has(id) && !stops.has(id);
}

/** The document an Autark node holds, as its run reads it: what its editor
 * holds, else what it loaded with (adapters/node/autkGrammarBehavior). */
function documentOf(node: Node): unknown {
    const data: any = node.data;
    return typeof data?.code === "string" && !isEmptySpecBuffer(data.code) ? data.code : data?.defaultCode;
}

/** Whether *deliveries* hold one that *others* do not. */
function holdsMore(deliveries: readonly IInteraction[], others: readonly IInteraction[]): boolean {
    return deliveries.some((delivery) => !others.some((other) => sameDelivery(other, delivery)));
}

/** Whether *deliveries* and *others* hold the same deliveries, in the same order. */
function sameList(deliveries: readonly IInteraction[], others: readonly IInteraction[]): boolean {
    return deliveries.length === others.length
        && deliveries.every((delivery, index) => sameDelivery(delivery, others[index]));
}

/** The selections the interaction edges brought *node* (its `data.interactions`). */
function heldBy(node: any): IInteraction[] {
    return Array.isArray(node?.data?.interactions) ? node.data.interactions : [];
}

/** Whether *stamps* and *others* are the same stamps, in the same order; none known is not the same. */
function sameStamps(stamps: readonly number[] | undefined, others: readonly number[]): boolean {
    return stamps !== undefined && stamps.length === others.length && stamps.every((stamp, index) => stamp === others[index]);
}

/** What a node holds that no selection reaches. */
const NOTHING: HeldDeliveries = { deliveries: [], stamps: [] };

/**
 * *node* holding *held*: as it was when it holds the same deliveries, in the
 * same order, chosen by the same stamps, so its effects do not run. Else with
 * a list of its own, whose stamps *stampsOf* keeps by the list, so every
 * effect on the list runs: the same pick made again reaches it as the same
 * deliveries by a newer stamp, and a reader keyed on the list, as the Map
 * Editor's (components/editFeatures/LayerWorkbench), reads it again.
 */
function holding(node: any, { deliveries, stamps }: HeldDeliveries, stampsOf: WeakMap<object, readonly number[]>): any {
    const list = heldBy(node);
    if (sameList(list, deliveries) && (deliveries.length === 0 || sameStamps(stampsOf.get(list), stamps))) return node;
    const given = [...deliveries];
    stampsOf.set(given, stamps);
    return { ...node, data: { ...node.data, interactions: given } };
}

/** *nodes*, each as *change* gives it: the same list when none changed. */
function eachNode(nodes: any[], change: (node: any) => any): any[] {
    let any = false;
    const next = nodes.map((node) => {
        const after = change(node);
        if (after !== node) any = true;
        return after;
    });
    return any ? next : nodes;
}

export function useInteractions({
    interactions, setInteractions, nodes, edges, reactFlow, setNodes,
}: {
    interactions: IInteraction[];
    setInteractions: React.Dispatch<React.SetStateAction<IInteraction[]>>;
    nodes: Node[];
    edges: Edge[];
    reactFlow: ReactFlowInstance;
    setNodes: React.Dispatch<React.SetStateAction<Node[]>>;
}) {
    // The views of each Autark node of several views that an edge can name,
    // by its document (utils/autkDocumentViews `viewDotIds`, its dots), each
    // document read once: null while it does not read, as while it is typed.
    const viewsReadRef = useRef(new Map<unknown, readonly string[] | null>());
    const dotsOf = (node: Node | undefined): readonly string[] | null => {
        if (node === undefined || getUnversionedFlowNodeType(node) != NodeType.AUTK_GRAMMAR) return null;
        const read = viewsReadRef.current;
        const written = documentOf(node);
        if (!read.has(written)) {
            if (read.size >= 64) read.clear();
            read.set(written, viewDotIds(written));
        }
        return read.get(written) ?? null;
    };
    const viewsAmong = (all: readonly Node[]) => {
        const views = new Map<string, readonly string[]>();
        for (const node of all) {
            const ids = dotsOf(node);
            if (ids !== null) views.set(node.id, ids);
        }
        return (id: string): readonly string[] => views.get(id) ?? [];
    };
    const nodesRef = useRef(nodes);
    nodesRef.current = nodes;

    // Every node records its selections through this one callback, whether
    // it was built here or received from a collaborator: the node that
    // changed gets priority 1, every other node's latest selection 0, each in
    // its place. Each view's selects are stamped from one count
    // (interactionRoutes `stampReport`): a view whose select was made now, a
    // pick or a clear a person makes, takes the next, made again or not; a
    // chart drawn again with no selection of its own and a view's select sent
    // again beside another view's pick keep theirs, and a selection a chart
    // puts back after a run takes back the one it had. A view of an Autark
    // node the report leaves out, as a redraw forgets one, keeps its last
    // select and its stamp while the node's document has it (`keptSelects`).
    const interactionsCallback = useCallback((details: any, nodeId: string) => {
        const dots = dotsOf(nodesRef.current.find((node) => node.id === nodeId));
        setInteractions((prevInteractions: IInteraction[]) => {
            const previous = prevInteractions.find((interaction) => interaction.nodeId == nodeId);
            const newest = newestStamp(prevInteractions);
            const kept = keptSelects(details, previous, dots);
            const stamps = stampReport(details, previous, newest, kept);
            const reported: IInteraction = {
                nodeId, details, priority: 1, stamps,
                newest: Math.max(newest, ...Object.values(stamps).map((stamp) => stamp.at)),
                ...(kept === undefined ? {} : { kept }),
            };
            let known = false;
            const newInteractions = prevInteractions.map((interaction) => {
                if (interaction.nodeId != nodeId) return { ...interaction, priority: 0 };
                known = true;
                return reported;
            });
            if (!known) newInteractions.push(reported);
            return newInteractions;
        });
    }, [setInteractions]);

    // The stamps each list a node holds was chosen by, by the list, to tell
    // the same deliveries by a newer stamp, a selection made again (`holding`).
    const stampsOfRef = useRef(new WeakMap<object, readonly number[]>());

    // The newest stamp given when each route came (`routeKey`), set as the
    // edges change (below): a selection that picks nothing darkens only what
    // a route that was there when it was told reaches. A route not stamped
    // yet came after every selection. When the selections are cleared, as a
    // dataflow opens, the count starts again, and every route came before
    // every selection.
    const routeStampsRef = useRef(new Map<string, number>());
    const newestSeenRef = useRef(0);
    const routeStampOf = (all: readonly IInteraction[]) => {
        const newest = newestStamp(all);
        const routeStamps = routeStampsRef.current;
        if (newest < newestSeenRef.current) for (const key of routeStamps.keys()) routeStamps.set(key, 0);
        newestSeenRef.current = newest;
        return (route: InteractionRoute): number => routeStamps.get(routeKey(route)) ?? newest;
    };

    // A selection goes along the interaction edges, as
    // providers/flow/interactionRoutes routes it (`chainedDeliveries`): over
    // each route out of its node, a pool taking it too, then on along a chain
    // of nodes that use the selections they receive. The chain never goes
    // through a pool, nor on from a view that shows nothing it receives, such
    // as a Simple View, which still takes what reaches it (`stopsAmong`). Each
    // selection goes with the node it came from, so a pool's echo can say
    // whose it is (utils/selectionEcho).
    // A view lights the newest selection that reaches it: every node that is
    // no pool holds, for the whole node or for each view of a node of several
    // views, the newest of what every node's latest selection gives it
    // (`resolveDeliveries`). A selection made or cleared in a view replaces
    // what the views linked straight to it lit, view by view. Further along
    // a chain, a cleared selection or a redraw takes back only its own, and
    // the view falls back to what still reaches it. A pick or a clear made
    // again is a new selection; a redraw with no selection of its own, a
    // selection put back after a run, and a view's selection sent again
    // beside another view's pick are not. A node that holds the same
    // deliveries, chosen by the same stamps, keeps its array, so its effects
    // do not run; one that holds a selection made again gets a new array.
    // A pool, as on main, holds what the selection that just changed (priority
    // 1) gives it over a route straight from its node, in place of what it
    // held, each delivery once, however many routes give it.
    const applyNewInteractions = useCallback(() => {
        const pools = poolsAmong(nodes);
        const isPool = (id: string) => pools.has(id);
        const passesOn = passesOnAmong(nodes);
        const routes = [...interactionRoutes(edges).values()];
        // By pool, then sender: what each selection that changed gives it.
        const given = new Map<string, Map<string, IInteraction[]>>();
        for (const interaction of interactions) {
            if (interaction.priority != 1) continue;
            for (const [receiver, deliveries] of chainedDeliveries(interaction.nodeId, interaction.details, routes, isPool, passesOn)) {
                if (!pools.has(receiver)) continue;
                const bySender = given.get(receiver) ?? new Map<string, IInteraction[]>();
                bySender.set(interaction.nodeId, deliveries);
                given.set(receiver, bySender);
            }
        }
        const resolved = resolveDeliveries(interactions, routes, isPool, passesOn, viewsAmong(nodes), routeStampOf(interactions));
        const stampsOf = stampsOfRef.current;

        setNodes((nds: any) =>
            eachNode(nds, (node: any) => {
                if (!pools.has(node.id)) return holding(node, resolved.get(node.id) ?? NOTHING, stampsOf);
                const bySender = given.get(node.id);
                if (!bySender) return node;
                const list: IInteraction[] = [];
                for (const deliveries of bySender.values()) {
                    for (const delivery of deliveries) {
                        if (!list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
                    }
                }
                return { ...node, data: { ...node.data, interactions: list } };
            })
        );
    }, [interactions]);

    // propagations only happen with in/out
    const applyNewPropagation = useCallback((propagationObj: IPropagation) => {
        let sendTo: string[] = [];

        let edges = reactFlow.getEdges();

        for (const edge of edges) {
            if (
                edge.target == propagationObj.nodeId ||
                edge.source == propagationObj.nodeId
            ) {
                // if one of the endpoints of the edge is responsible for the propagation
                let targetNode = reactFlow.getNode(edge.target) as Node;
                let sourceNode = reactFlow.getNode(edge.source) as Node;

                if (
                    isInteractionEdge(edge) &&
                    getUnversionedFlowNodeType(targetNode) == NodeType.DATA_POOL &&
                    getUnversionedFlowNodeType(sourceNode) == NodeType.DATA_POOL
                ) {
                    if (edge.target != propagationObj.nodeId) {
                        sendTo.push(edge.target);
                    }

                    if (edge.source != propagationObj.nodeId) {
                        sendTo.push(edge.source);
                    }
                }
            }
        }

        setNodes((nds: any) =>
            nds.map((node: any) => {
                if (sendTo.includes(node.id)) {
                    const newPropagation = node.data.newPropagation != undefined
                        ? !node.data.newPropagation
                        : true;
                    return {
                        ...node,
                        data: {
                            ...node.data,
                            propagation: { ...propagationObj.propagation },
                            newPropagation,
                        },
                    };
                }
                return { ...node, data: { ...node.data, propagation: undefined } };
            })
        );
    }, []);

    useEffect(() => {
        applyNewInteractions();
    }, [interactions]);

    // A selection follows the interaction edges as they change, however they
    // change: drawn, deleted with a node, opened with a dataflow, or received
    // from a collaborator or an agent. Each edge is two routes, one each way,
    // out of a node's own handle or a view's and into one, and a selection
    // goes on along a chain of nodes that use the selections they receive,
    // never through a pool (providers/flow/interactionRoutes), by the routing
    // rules above. Every node that is no pool holds again the newest of what
    // reaches it after the change, view by view (`resolveDeliveries`): that
    // takes back what no longer reaches it, hands it what now does, and falls
    // back to an older selection that still reaches it. A pool, as on main,
    // loses what a selection no longer gives it, as a route that goes takes
    // back what its sender gave over it, unless a route left still gives it,
    // and takes what a new route of its own gives it, when its sender's
    // selection picks something.
    const routesRef = useRef(new Map<string, InteractionRoute>());
    // The pools, and the views a chain stops at, as the routes above found
    // them, to judge the routes of such a node deleted since.
    const poolsRef = useRef(new Set<string>());
    const stopsRef = useRef(new Set<string>());
    const interactionsRef = useRef(interactions);
    interactionsRef.current = interactions;
    useEffect(() => {
        const routes = interactionRoutes(edges);
        const before = routesRef.current;
        routesRef.current = routes;
        const pools = poolsAmong(nodes);
        const poolsBefore = poolsRef.current;
        poolsRef.current = pools;
        const stops = stopsAmong(nodes);
        const stopsBefore = stopsRef.current;
        stopsRef.current = stops;
        const removed = [...before].filter(([key]) => !routes.has(key)).map(([, route]) => route);
        const added = [...routes].filter(([key]) => !before.has(key)).map(([, route]) => route);
        if (removed.length === 0 && added.length === 0) return;
        const routeStamps = routeStampsRef.current;
        for (const route of removed) routeStamps.delete(routeKey(route));
        for (const route of added) routeStamps.set(routeKey(route), newestStamp(interactionsRef.current));

        // Each node's latest selection.
        const latest = new Map(interactionsRef.current.map((interaction) => [interaction.nodeId, interaction]));
        const isPool = (id: string) => pools.has(id);
        const wasPool = (id: string) => pools.has(id) || poolsBefore.has(id);
        const passesOn = (id: string) => !stops.has(id);
        const passedOn = (id: string) => !stops.has(id) && !stopsBefore.has(id);
        // What *sender*'s latest selection gives each node, through the
        // routes after the change (`now`) and before it (`then`).
        const chainsOver = (
            over: Map<string, InteractionRoute>, pool: (id: string) => boolean, passes: (id: string) => boolean,
        ) => {
            const found = new Map<string, Map<string, IInteraction[]>>();
            return (sender: string) => {
                let given = found.get(sender);
                if (!given) {
                    given = chainedDeliveries(sender, latest.get(sender)?.details, over.values(), pool, passes);
                    found.set(sender, given);
                }
                return given;
            };
        };
        const now = chainsOver(routes, isPool, passesOn);
        const then = chainsOver(before, wasPool, passedOn);

        // By pool, then sender: what the sender's latest selection still gives it.
        const takeBack = new Map<string, Map<string, IInteraction[]>>();
        const keepOnly = (receiver: string, sender: string) => {
            const bySender = takeBack.get(receiver) ?? new Map<string, IInteraction[]>();
            bySender.set(sender, now(sender).get(receiver) ?? []);
            takeBack.set(receiver, bySender);
        };
        for (const { from, to } of removed) if (isPool(to)) keepOnly(to, from);
        for (const sender of latest.keys()) {
            for (const [receiver, gave] of then(sender)) {
                if (isPool(receiver) && holdsMore(gave, now(sender).get(receiver) ?? [])) keepOnly(receiver, sender);
            }
        }

        // A pool takes what a new route of its own gives it, the last route's.
        const deliver = new Map<string, IInteraction[]>();
        for (const { from, to } of added) {
            if (!isPool(to) || isPool(from) || !holdsSelection(latest.get(from))) continue;
            const given = now(from).get(to) ?? [];
            if (given.length > 0) deliver.set(to, given);
        }
        const resolved = resolveDeliveries(
            interactionsRef.current, [...routes.values()], isPool, passesOnAmong(nodes), viewsAmong(nodes),
            routeStampOf(interactionsRef.current),
        );
        const stampsOf = stampsOfRef.current;

        setNodes((nds: any) =>
            eachNode(nds, (node: any) => {
                if (!pools.has(node.id)) return holding(node, resolved.get(node.id) ?? NOTHING, stampsOf);
                const held = heldBy(node);
                const given = deliver.get(node.id);
                if (given && !given.every((delivery) => held.some((entry) => sameDelivery(entry, delivery)))) {
                    return { ...node, data: { ...node.data, interactions: given } };
                }
                const gone = takeBack.get(node.id);
                if (!gone) return node;
                const kept = held.filter((entry) => {
                    const still = gone.get(entry?.nodeId);
                    return still === undefined || still.some((delivery) => sameDelivery(delivery, entry));
                });
                if (kept.length === held.length) return node;
                return { ...node, data: { ...node.data, interactions: kept } };
            })
        );
    }, [edges]);

    return { applyNewPropagation, interactionsCallback };
}
