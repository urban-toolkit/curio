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
    // changed gets priority 1, every other node's latest selection 0.
    const interactionsCallback = useCallback((details: any, nodeId: string) => {
        setInteractions((prevInteractions: IInteraction[]) => {
            let newInteractions: IInteraction[] = [];
            let newNode = true;

            for(const interaction of prevInteractions){
                if(interaction.nodeId == nodeId){
                    newInteractions.push({nodeId: nodeId, details: details, priority: 1});
                    newNode = false;
                }else{
                    newInteractions.push({...interaction, priority: 0});
                }
            }

            if(newNode)
                newInteractions.push({nodeId: nodeId, details: details, priority: 1});

            return newInteractions;
        });
    }, [setInteractions]);

    // The selection that just changed (priority 1) goes along the interaction
    // edges, as providers/flow/interactionRoutes routes it
    // (`chainedDeliveries`): over each route out of its node, a pool taking
    // it too, then on along a chain of views that show the selections they
    // receive. The chain never goes through a pool, nor on from a view that
    // shows nothing it receives, such as a Simple View, which still takes
    // what reaches it (`stopsAmong`). Each selection goes with the node it
    // came from, so a pool's echo can say whose it is (utils/selectionEcho).
    // A node it reaches holds what it gives it, each delivery once, however
    // many routes give it; a node it does not reach keeps what it held.
    const applyNewInteractions = useCallback(() => {
        const pools = poolsAmong(nodes);
        const stops = stopsAmong(nodes);
        const routes = [...interactionRoutes(edges).values()];
        const toSend = new Map<string, IInteraction[]>();
        for (const interaction of interactions) {
            if (interaction.priority != 1) continue;
            const given = chainedDeliveries(
                interaction.nodeId, interaction.details, routes, (id) => pools.has(id), (id) => !stops.has(id),
            );
            for (const [receiver, deliveries] of given) {
                const list = toSend.get(receiver) ?? [];
                for (const delivery of deliveries) {
                    if (!list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
                }
                toSend.set(receiver, list);
            }
        }

        setNodes((nds: any) =>
            nds.map((node: any) => {
                const given = toSend.get(node.id);
                return given ? { ...node, data: { ...node.data, interactions: given } } : node;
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
    // goes on along a chain of views that show the selections they receive,
    // never through a pool (providers/flow/interactionRoutes), by the routing
    // rules above: a pool takes a chart's selection, two views take each
    // other's, and two pools exchange none. What each node's latest
    // selection gives every node is compared over the routes before the
    // change and after it. A node loses what a selection no longer gives it,
    // as a route that goes takes back what its sender gave over it, unless a
    // route left still gives it. Only a selection that picks something is
    // handed over: a pool takes what a new route of its own gives it, and
    // any other node what each selection a new route or a chain gives it
    // anew, all at once, the latest last. A change that gives nothing the
    // receiver does not hold already hands nothing over.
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
        // A node that is no pool takes what each selection a new route or a
        // chain hands it gives it, every one at once, the latest last.
        const newRoutes = new Set(added.map(({ from, to }) => JSON.stringify([from, to])));
        const holders = [...latest.values()]
            .filter((interaction) => !isPool(interaction.nodeId) && holdsSelection(interaction))
            .sort((a, b) => Number(a.priority === 1) - Number(b.priority === 1));
        for (const { nodeId: sender } of holders) {
            for (const [receiver, gives] of now(sender)) {
                if (isPool(receiver)) continue;
                const handed = newRoutes.has(JSON.stringify([sender, receiver]))
                    || holdsMore(gives, then(sender).get(receiver) ?? []);
                if (!handed) continue;
                const list = deliver.get(receiver) ?? [];
                for (const delivery of gives) {
                    if (!list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
                }
                deliver.set(receiver, list);
            }
        }
        if (takeBack.size === 0 && deliver.size === 0) return;

        setNodes((nds: any) =>
            nds.map((node: any) => {
                const held: IInteraction[] = Array.isArray(node.data?.interactions) ? node.data.interactions : [];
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
