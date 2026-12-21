// Interactions between linked nodes, and propagations between Data Pools.
import React, { useCallback, useEffect, useRef } from "react";
import type { Edge, Node, ReactFlowInstance } from "reactflow";
import { NodeType } from "../../constants";
import { isInteractionEdge } from "../../contracts/interactionEdges";
import { showsReceivedSelections } from "../../registry/interactionRoles";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { isActiveSelect } from "../../utils/selectionMatch";
import type { IInteraction, IPropagation } from "./flowTypes";
import {
    chainedDeliveries, interactionRoutes, sameDelivery, type InteractionRoute,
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
    // Every node records its selections through this one callback, whether
    // it was built here or received from a collaborator: the node that
    // changed gets priority 1, every other node's latest selection 0. The
    // list holds them in the order they were made, the newest last: the
    // node's selection moves to the end, but for a report the same as its
    // last one (`sameDelivery`), which keeps its place, so a chart that tells
    // again what it held is no newer.
    const interactionsCallback = useCallback((details: any, nodeId: string) => {
        setInteractions((prevInteractions: IInteraction[]) => {
            const reported: IInteraction = { nodeId, details, priority: 1 };
            const previous = prevInteractions.find((interaction) => interaction.nodeId == nodeId);
            const keepsPlace = previous !== undefined && sameDelivery(previous, reported);
            const newInteractions: IInteraction[] = [];
            for (const interaction of prevInteractions) {
                if (interaction.nodeId != nodeId) newInteractions.push({ ...interaction, priority: 0 });
                else if (keepsPlace && interaction === previous) newInteractions.push(reported);
            }
            if (!keepsPlace) newInteractions.push(reported);
            return newInteractions;
        });
    }, [setInteractions]);

    // The selection that just changed (priority 1) goes along the interaction
    // edges, as providers/flow/interactionRoutes routes it
    // (`chainedDeliveries`): over each route out of its node, a pool taking
    // it too, then on along a chain of nodes that use the selections they
    // receive. The chain never goes through a pool, nor on from a view that
    // shows nothing it receives, such as a Simple View, which still takes
    // what reaches it (`stopsAmong`). Each selection goes with the node it
    // came from, so a pool's echo can say whose it is (utils/selectionEcho).
    // A view lights the latest selection that reaches it, the last one it
    // holds. A pool, and a node a route straight from the selection's node
    // gives it to (the first hop), hold what it gives them in place of what
    // they held, each delivery once, however many routes give it, as on
    // main: a cleared selection, or a chart drawn again, clears them. Further
    // along the chain, a node keeps every other node's selection it holds:
    // what this selection gave it before goes, and what it gives it now that
    // picks something comes last, so a report that picks nothing leaves the
    // rest. A node it gives again just what it gave keeps what it holds, in
    // its order, and a node it does not reach keeps what it held.
    const applyNewInteractions = useCallback(() => {
        const pools = poolsAmong(nodes);
        const stops = stopsAmong(nodes);
        const routes = [...interactionRoutes(edges).values()];
        // By receiver, then sender: what each selection that changed gives it.
        const given = new Map<string, Map<string, IInteraction[]>>();
        // The nodes their first hop reaches, every pool they reach among them.
        const firstHop = new Set<string>();
        for (const interaction of interactions) {
            if (interaction.priority != 1) continue;
            const reached = chainedDeliveries(
                interaction.nodeId, interaction.details, routes, (id) => pools.has(id), (id) => !stops.has(id), firstHop,
            );
            for (const [receiver, deliveries] of reached) {
                const bySender = given.get(receiver) ?? new Map<string, IInteraction[]>();
                bySender.set(interaction.nodeId, deliveries);
                given.set(receiver, bySender);
            }
        }

        setNodes((nds: any) =>
            nds.map((node: any) => {
                const bySender = given.get(node.id);
                if (!bySender) return node;
                if (firstHop.has(node.id)) {
                    const list: IInteraction[] = [];
                    for (const deliveries of bySender.values()) {
                        for (const delivery of deliveries) {
                            if (!list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
                        }
                    }
                    return { ...node, data: { ...node.data, interactions: list } };
                }
                const held = heldBy(node);
                const passed = [...bySender.values()].flat().filter((delivery) => holdsSelection(delivery));
                if (sameList(held.filter((entry) => bySender.has(entry?.nodeId)), passed)) return node;
                const kept = held.filter((entry) => !bySender.has(entry?.nodeId));
                return { ...node, data: { ...node.data, interactions: [...kept, ...passed] } };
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
    // rules above: a pool takes a chart's selection, two views take each
    // other's, and two pools exchange none. What each node's latest
    // selection gives every node is compared over the routes before the
    // change and after it. A node loses what a selection no longer gives it,
    // as a route that goes takes back what its sender gave over it, unless a
    // route left still gives it, and a pool takes what a new route of its
    // own gives it, when its sender's selection picks something, as on main.
    // Any other node whose reach changed, the deliveries that pick something
    // which the latest selections give it, holds every one that reaches it
    // now, over the first hop or along the chain, in the order the
    // selections were made, the newest last: that one change takes back what
    // no longer reaches it, hands it what now does, and falls back to an
    // older selection that still reaches it. A node whose reach did not
    // change keeps what it held, less what no selection gives it any more.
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

        // Each node's latest selection, in the order they were made, the newest last.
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

        // By receiver, then sender: what the sender's latest selection still gives it.
        const takeBack = new Map<string, Map<string, IInteraction[]>>();
        const keepOnly = (receiver: string, sender: string) => {
            const bySender = takeBack.get(receiver) ?? new Map<string, IInteraction[]>();
            bySender.set(sender, now(sender).get(receiver) ?? []);
            takeBack.set(receiver, bySender);
        };
        for (const { from, to } of removed) keepOnly(to, from);
        for (const sender of latest.keys()) {
            for (const [receiver, gave] of then(sender)) {
                if (holdsMore(gave, now(sender).get(receiver) ?? [])) keepOnly(receiver, sender);
            }
        }

        // A pool takes what a new route of its own gives it, the last route's.
        const deliver = new Map<string, IInteraction[]>();
        for (const { from, to } of added) {
            if (!isPool(to) || isPool(from) || !holdsSelection(latest.get(from))) continue;
            const given = now(from).get(to) ?? [];
            if (given.length > 0) deliver.set(to, given);
        }
        // Every node that is no pool: the deliveries that pick something
        // which the latest selections give it, after the change, the newest
        // selection last, and before it.
        const reach = new Map<string, IInteraction[]>();
        const reachBefore = new Map<string, IInteraction[]>();
        const addLive = (into: Map<string, IInteraction[]>, receiver: string, deliveries: readonly IInteraction[]) => {
            if (isPool(receiver)) return;
            const list = into.get(receiver) ?? [];
            for (const delivery of deliveries) {
                if (holdsSelection(delivery) && !list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
            }
            into.set(receiver, list);
        };
        for (const sender of latest.keys()) {
            for (const [receiver, gives] of now(sender)) addLive(reach, receiver, gives);
            for (const [receiver, gave] of then(sender)) addLive(reachBefore, receiver, gave);
        }
        // The nodes whose reach changed: each holds its reach now.
        const reachChanged = new Set([...reach.keys(), ...reachBefore.keys()].filter((id) => {
            const reachesNow = reach.get(id) ?? [];
            const reachedThen = reachBefore.get(id) ?? [];
            return holdsMore(reachesNow, reachedThen) || holdsMore(reachedThen, reachesNow);
        }));
        if (takeBack.size === 0 && deliver.size === 0 && reachChanged.size === 0) return;

        setNodes((nds: any) =>
            nds.map((node: any) => {
                const held = heldBy(node);
                if (reachChanged.has(node.id)) {
                    const reaches = reach.get(node.id) ?? [];
                    return sameList(held, reaches) ? node : { ...node, data: { ...node.data, interactions: reaches } };
                }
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
