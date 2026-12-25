// Interactions between linked nodes, and propagations between Data Pools.
import React, { useCallback, useEffect, useRef } from "react";
import type { Edge, Node, ReactFlowInstance } from "reactflow";
import { isInteractionEdge } from "../../contracts/interactionEdges";
import { isAutarkNodeType, isDataPoolNodeType, isSimpleViewNodeType } from "../../registry/declaredNodes";
import { isVegaLiteNodeType } from "../../registry/vegaLiteNodes";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { holdsSelection, isForOthers, isToldByItself } from "../../utils/references/selectionTags";
import type { IInteraction, IPropagation } from "./flowTypes";
import {
    byNewestHeld, deliveriesOver, interactionRoutes, ownRoutes, received, receivedByMap, routesOfEdge, sameDelivery,
    type InteractionRoute,
} from "./interactionRoutes";

/** Whether *node* is a Data Pool, a package's too (registry/declaredNodes). */
const isPoolNode = (node: Node) => isDataPoolNodeType(getUnversionedFlowNodeType(node));

/** The routes among *routes* out of *sender* into *receiver*. */
function routesBetween(routes: Iterable<InteractionRoute>, sender: string, receiver: string): InteractionRoute[] {
    return [...routes].filter((route) => route.from === sender && route.to === receiver);
}

/**
 * The routes over which *nodes* joined by *edges* get their own selections back
 * (`ownRoutes`): a Vega-Lite chart's and a Simple View's, which light rows only
 * by the selections they receive. An Autark node lights its own as it is made.
 */
function ownRoutesAmong(nodes: Node[], edges: Edge[]): Map<string, InteractionRoute> {
    const kinds = new Map(nodes.map((node) => [node.id, getUnversionedFlowNodeType(node)]));
    return ownRoutes(
        edges,
        (id) => isDataPoolNodeType(kinds.get(id)),
        (id) => isVegaLiteNodeType(kinds.get(id)) || isSimpleViewNodeType(kinds.get(id)),
    );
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

    // Each view's report, as it was last sent on.
    const sentRef = useRef(new Map<string, unknown>());

    // responsible for flow of already connected nodes
    const applyNewInteractions = useCallback(() => {
        // The report told last (priority 1), and before it any other not sent
        // on yet: the charts a run draws in one moment tell theirs together.
        let newInteractions = interactions
            .filter(({ nodeId, details, priority }) => priority == 1 || sentRef.current.get(nodeId) !== details)
            .sort((a, b) => a.priority - b.priority);
        sentRef.current = new Map(interactions.map(({ nodeId, details }) => [nodeId, details]));

        let toSend: Record<string, IInteraction[]> = {};
        let interactedIds: string[] = newInteractions.map(
            (interaction: IInteraction) => {
                return interaction.nodeId;
            }
        );
        let poolsIds: string[] = [];

        // Each selection goes out with the node it came from, so a pool's echo
        // can say whose it is (utils/selectionEcho).
        const detailsOf = new Map<string, any>();
        for (const interaction of newInteractions) {
            detailsOf.set(interaction.nodeId, interaction.details);
        }

        for (let i = 0; i < nodes.length; i++) {
            if (isPoolNode(nodes[i])) {
                poolsIds.push(nodes[i].id);
            }
        }

        // What a route carries of its sender's selection (providers/flow/
        // interactionRoutes): every view's selects out of a node's own handle,
        // one view's out of that view's, to the view a view's handle names or
        // the whole node. A node gets each once, however many interaction
        // edges join the two.
        // A route that carries nothing leaves its receiver as it was.
        // One view's selects go out at priority 1 though another's are newer:
        // the report says whether a person just made them.
        const send = (route: InteractionRoute) => {
            const report = detailsOf.get(route.from);
            for (const delivery of deliveriesOver(route.from, report, [route])) {
                const list = toSend[route.to] ?? (toSend[route.to] = []);
                if (list.some((held) => sameDelivery(held, delivery))) continue;
                const told = Object.fromEntries(Object.keys(delivery.details).map((select) => [select, report[select]]));
                list.push(isToldByItself(told) ? { ...delivery, byItself: true } : delivery);
            }
        };

        for (let i = 0; i < edges.length; i++) {
            let targetNode = reactFlow.getNode(edges[i].target) as Node;
            let sourceNode = reactFlow.getNode(edges[i].source) as Node;

                if (
                    isInteractionEdge(edges[i]) &&
                    !(isPoolNode(targetNode) && isPoolNode(sourceNode))
                ) {
                const [forward, backward] = routesOfEdge(edges[i]);
                const sourcePool = poolsIds.includes(edges[i].source);
                const targetPool = poolsIds.includes(edges[i].target);
                const sourceInteracted = interactedIds.includes(edges[i].source);
                const targetInteracted = interactedIds.includes(edges[i].target);

                if (sourceInteracted && targetPool) {
                    // then the target is the pool
                    send(forward);
                } else if (targetInteracted && sourcePool) {
                    // then the source is the pool
                    send(backward);
                } else if (!sourcePool && !targetPool) {
                    // Direct interaction edge between two non-pool nodes
                    // (e.g. AutkMap ↔ AutkPlot linked brushing).
                    if (sourceInteracted) send(forward);
                    if (targetInteracted) send(backward);
                }
            }
        }

        // A view linked directly gets its own back too.
        for (const route of ownRoutesAmong(nodes, edges).values()) send(route);

        // Each receiver's by the view they came from, the one told last at the
        // end, and its newest selection last. A pool takes them all; a view
        // holds one view's, the newest, its own among them (`received`), and
        // an Autark node what a Map Editor node's pick leaves lit beside the
        // pick (`receivedByMap`).
        setNodes((nds: any) =>
            nds.map((node: any) => {
                const given = toSend[node.id];
                if (given === undefined) return node;
                const byView = interactedIds.map((id) => given
                    .filter((delivery) => delivery.nodeId === id)
                    .sort((a, b) => Number(!!b.byItself) - Number(!!a.byItself)));
                const held: IInteraction[] = Array.isArray(node.data.interactions) ? node.data.interactions : [];
                const order = byNewestHeld(held);
                const holds = isAutarkNodeType(getUnversionedFlowNodeType(node)) ? receivedByMap : received;
                const next = poolsIds.includes(node.id)
                    ? byView.flat()
                    : byView.sort((a, b) => order(a[a.length - 1], b[b.length - 1]))
                        .reduce((now, deliveries) => holds(now, deliveries, node.id), held);
                return next === held ? node : { ...node, data: { ...node.data, interactions: next } };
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
                    isPoolNode(targetNode) &&
                    isPoolNode(sourceNode)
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
    // out of a node's own handle or a view's and into one
    // (providers/flow/interactionRoutes). A route that goes takes back from
    // its receiver what its sender delivered over it, unless a route left
    // between the two still carries it; a new route hands its receiver what
    // the sender's latest selection gives it over every route between them,
    // by the routing rules above: a pool takes a chart's selection, two views
    // take each other's, and two pools exchange none. A new route that gives
    // nothing selected, or nothing the receiver does not hold already, hands
    // nothing over. A view's route to itself (`ownRoutesAmong`) comes with its
    // first link and goes with its last, or when a Data Pool that marks rows
    // starts to feed it, and what another new route gives the view goes before
    // its own. The routes there were are read off the edges as they were, by
    // what each node is known to be now: a package's chart can reach the canvas
    // before its template is registered.
    const edgesRef = useRef<Edge[]>([]);
    const interactionsRef = useRef(interactions);
    interactionsRef.current = interactions;
    useEffect(() => {
        const [routes, before] = [edges, edgesRef.current]
            .map((these) => new Map([...ownRoutesAmong(nodes, these), ...interactionRoutes(these)]));
        edgesRef.current = edges;
        const removed = [...before].filter(([key]) => !routes.has(key)).map(([, route]) => route);
        const added = [...routes].filter(([key]) => !before.has(key)).map(([, route]) => route);
        if (removed.length === 0 && added.length === 0) return;

        const latest = new Map(interactionsRef.current.map((interaction) => [interaction.nodeId, interaction]));
        // What *sender*'s latest selection gives *receiver* over the routes between them now.
        const carried = (sender: string, receiver: string) =>
            deliveriesOver(sender, latest.get(sender)?.details, routesBetween(routes.values(), sender, receiver));

        // By receiver, then sender: what the routes left between the two still carry.
        const takeBack = new Map<string, Map<string, IInteraction[]>>();
        for (const { from, to } of removed) {
            const bySender = takeBack.get(to) ?? new Map<string, IInteraction[]>();
            bySender.set(from, carried(from, to));
            takeBack.set(to, bySender);
        }

        const isPool = (id: string) => {
            const node = reactFlow.getNode(id);
            return node != null && isPoolNode(node);
        };
        const deliver = new Map<string, IInteraction[]>();
        for (const { from, to } of added) {
            if (isPool(from) || (from === to && isForOthers(latest.get(from)?.details))) continue;
            const given = carried(from, to);
            if (given.some(({ details }) => holdsSelection(details))) deliver.set(to, given);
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
