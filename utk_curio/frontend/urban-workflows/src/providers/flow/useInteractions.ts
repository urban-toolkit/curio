// Interactions between linked nodes, and propagations between Data Pools.
import React, { useCallback, useEffect, useRef } from "react";
import type { Edge, Node, ReactFlowInstance } from "reactflow";
import { NodeType } from "../../constants";
import { isInteractionEdge } from "../../contracts/interactionEdges";
import { isView, passesSelectionsOn } from "../../registry/interactionRoles";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { isActiveSelect } from "../../utils/selectionMatch";
import type { IInteraction, IPropagation } from "./flowTypes";
import {
    carryPick, deliveriesAlong, deliveriesOver, interactionRoutes, isToldAgain, routesOfEdge, sameDelivery,
    type InteractionRoute,
} from "./interactionRoutes";

/** Whether *interaction* holds a selection that picks something. */
function holdsSelection(interaction: IInteraction | undefined): boolean {
    return Object.values(interaction?.details ?? {}).some((detail: any) => isActiveSelect(detail));
}

/** The routes among *routes* out of *sender* into *receiver*. */
function routesBetween(routes: Iterable<InteractionRoute>, sender: string, receiver: string): InteractionRoute[] {
    return [...routes].filter((route) => route.from === sender && route.to === receiver);
}

/** The selections the interaction edges brought *node* (its `data.interactions`). */
function heldBy(node: any): IInteraction[] {
    return Array.isArray(node?.data?.interactions) ? node.data.interactions : [];
}

/** *node* holding *interactions*. */
function holding(node: any, interactions: IInteraction[]): any {
    return { ...node, data: { ...node.data, interactions } };
}

/** *node* with only the selections it holds that *keeps* keeps. */
function holdingOnly(node: any, keeps: (entry: IInteraction) => boolean): any {
    const held = heldBy(node);
    const kept = held.filter(keeps);
    return kept.length === held.length ? node : holding(node, kept);
}

/** Whether *node* shows a selection it received from a node other than *sender*. */
function showsAnother(node: any, sender: string): boolean {
    return heldBy(node).some((entry) => entry?.nodeId !== sender && holdsSelection(entry));
}

/** Where each node's latest selection (*reports*) goes over *routes*, among
 * *nodes*, whose part in a chain is read off their types
 * (registry/interactionRoles). */
function reachOver(routes: Iterable<InteractionRoute>, nodes: readonly Node[], reports: readonly IInteraction[]) {
    const all = [...routes];
    const types = new Map(nodes.map((node) => [node.id, getUnversionedFlowNodeType(node)]));
    const latest = new Map(reports.map((report) => [report.nodeId, report.details]));
    const found = new Map<string, Map<string, IInteraction[]>>();
    /** What *sender*'s selection gives the views further along a chain, by view (interactionRoutes `deliveriesAlong`). */
    const along = (sender: string): Map<string, IInteraction[]> => {
        const given = found.get(sender) ?? deliveriesAlong(
            sender, latest.get(sender), all, (id) => isView(types.get(id)), (id) => passesSelectionsOn(types.get(id)),
        );
        found.set(sender, given);
        return given;
    };
    /** Whether its sender's selection still gives *receiver* what it holds as *entry*, over an edge between the two or along a chain. */
    const brings = (entry: IInteraction, receiver: string): boolean => [
        ...deliveriesOver(entry?.nodeId, latest.get(entry?.nodeId), routesBetween(all, entry?.nodeId, receiver)),
        ...(along(entry?.nodeId).get(receiver) ?? []),
    ].some((delivery) => sameDelivery(delivery, entry));
    /** Whether an edge is there that *receiver* got *entry* over. */
    const isStraight = (entry: IInteraction, receiver: string): boolean => routesBetween(all, entry?.nodeId, receiver)
        .some((route) => route.fromView === (entry.fromView ?? null) && route.toView === (entry.toView ?? null));
    return { along, brings, isStraight };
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

    // Each node's latest report, which tells a brush told again from a new
    // one. A new report that another node's overtook in its render was never
    // routed, and is left out.
    const routedRef = useRef(new Map<string, any>());

    // responsible for flow of already connected nodes
    const applyNewInteractions = useCallback(() => {
        let newInteractions = interactions.filter((interaction) => {
            return interaction.priority == 1;
        }); //priority == 1 means that this is a new or updated interaction

        let toSend: Record<string, IInteraction[]> = {};
        let interactedIds: string[] = newInteractions.map(
            (interaction: IInteraction) => {
                return interaction.nodeId;
            }
        );
        let poolsIds: string[] = [];

        // Each selection goes out with the node it came from, so a pool's echo
        // can say whose it is (utils/selectionEcho).
        const detailsOf = new Map<string, unknown>();
        for (const interaction of newInteractions) {
            detailsOf.set(interaction.nodeId, interaction.details);
        }

        for (let i = 0; i < nodes.length; i++) {
            if (getUnversionedFlowNodeType(nodes[i]) == NodeType.DATA_POOL) {
                poolsIds.push(nodes[i].id);
            }
        }

        // What a route carries of its sender's selection (providers/flow/
        // interactionRoutes): every view's selects out of a node's own handle,
        // one view's out of that view's, to the view a view's handle names or
        // the whole node. A node gets each once, however many interaction
        // edges join the two.
        // A route that carries nothing leaves its receiver as it was.
        const send = (route: InteractionRoute) => {
            for (const delivery of deliveriesOver(route.from, detailsOf.get(route.from), [route])) {
                const list = toSend[route.to] ?? (toSend[route.to] = []);
                if (!list.some((held) => sameDelivery(held, delivery))) list.push(delivery);
            }
        };

        for (let i = 0; i < edges.length; i++) {
            let targetNode = reactFlow.getNode(edges[i].target) as Node;
            let sourceNode = reactFlow.getNode(edges[i].source) as Node;

                if (
                    isInteractionEdge(edges[i]) &&
                    !(
                        getUnversionedFlowNodeType(targetNode) == NodeType.DATA_POOL &&
                        getUnversionedFlowNodeType(sourceNode) == NodeType.DATA_POOL
                    )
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

        // Then it goes on along a chain, to views no edge of its node brings
        // it to. There, the selection a person makes replaces what the view
        // holds. Any other report, an agent's selection, one put back or told
        // again, or a cleared one, goes to a view that holds this node's
        // selection already, or that shows no other, received or its own. A
        // view that held this node's selection along a chain, and gets
        // nothing of the report, holds it no more.
        const reach = reachOver(interactionRoutes(edges).values(), nodes, interactions);
        const ownOf = new Map(interactions.map((interaction) => [interaction.nodeId, interaction]));
        const routed = routedRef.current;
        const toldAgain = ({ nodeId, details }: IInteraction) => isToldAgain(details, routed.get(nodeId));
        const again = newInteractions.find(toldAgain);
        routedRef.current = new Map(interactions
            .filter((report) => report.priority == 1 || report.details === routed.get(report.nodeId) || toldAgain(report))
            .map(({ nodeId, details }) => [nodeId, details]));
        const takes = (node: any, report: IInteraction, deliveries: IInteraction[]): boolean =>
            (report !== again && carryPick(deliveries, report.details))
            || heldBy(node).some((entry) => entry?.nodeId === report.nodeId)
            || !(showsAnother(node, report.nodeId) || holdsSelection(ownOf.get(node.id)));

        setNodes((nds: any) =>
            nds.map((node: any) => {
                if (toSend[node.id] != undefined) {
                    // A brush told again takes no view from another selection.
                    if (again && isView(getUnversionedFlowNodeType(node)) && showsAnother(node, again.nodeId)) return node;
                    return holding(node, toSend[node.id]);
                }
                for (const report of newInteractions) {
                    const deliveries = reach.along(report.nodeId).get(node.id);
                    if (deliveries) return takes(node, report, deliveries) ? holding(node, deliveries) : node;
                }
                return holdingOnly(node, (entry) => (
                    !interactedIds.includes(entry?.nodeId) || reach.isStraight(entry, node.id) || reach.brings(entry, node.id)
                ));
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
    // out of a node's own handle or a view's and into one
    // (providers/flow/interactionRoutes). A route that goes takes back from
    // its receiver what its sender delivered over it, unless a route left
    // between the two still carries it; a new route hands its receiver what
    // the sender's latest selection gives it over every route between them,
    // by the routing rules above: a pool takes a chart's selection, two views
    // take each other's, and two pools exchange none. A new route that gives
    // nothing the receiver does not hold already hands nothing over. A
    // selection a view holds along a chain is taken back once no edge and no
    // chain brings it any more.
    const routesRef = useRef(new Map<string, InteractionRoute>());
    const interactionsRef = useRef(interactions);
    interactionsRef.current = interactions;
    useEffect(() => {
        const routes = interactionRoutes(edges);
        const before = routesRef.current;
        routesRef.current = routes;
        const removed = [...before].filter(([key]) => !routes.has(key)).map(([, route]) => route);
        const added = [...routes].filter(([key]) => !before.has(key)).map(([, route]) => route);
        if (removed.length === 0 && added.length === 0) return;

        const latest = new Map(interactionsRef.current.map((interaction) => [interaction.nodeId, interaction]));
        // What *sender*'s latest selection gives *receiver* over the routes between them now.
        const carried = (sender: string, receiver: string) =>
            deliveriesOver(sender, latest.get(sender)?.details, routesBetween(routes.values(), sender, receiver));

        // By receiver: the senders a route goes from.
        const takeBack = new Map<string, Set<string>>();
        for (const { from, to } of removed) takeBack.set(to, (takeBack.get(to) ?? new Set()).add(from));

        const isPool = (id: string) => {
            const node = reactFlow.getNode(id);
            return node != null && getUnversionedFlowNodeType(node) == NodeType.DATA_POOL;
        };
        const deliver = new Map<string, IInteraction[]>();
        for (const { from, to } of added) {
            if (isPool(from) || !holdsSelection(latest.get(from))) continue;
            const given = carried(from, to);
            if (given.length > 0) deliver.set(to, given);
        }
        if (takeBack.size === 0 && deliver.size === 0 && ![...latest.values()].some(holdsSelection)) return;
        const reach = reachOver(routes.values(), nodes, interactionsRef.current);

        setNodes((nds: any) =>
            nds.map((node: any) => {
                const held = heldBy(node);
                const given = deliver.get(node.id);
                if (given && !given.every((delivery) => held.some((entry) => sameDelivery(entry, delivery)))) {
                    return holding(node, given);
                }
                const gone = takeBack.get(node.id);
                return holdingOnly(node, (entry) => (
                    (!gone?.has(entry?.nodeId) && reach.isStraight(entry, node.id)) || reach.brings(entry, node.id)
                ));
            })
        );
    }, [edges]);

    return { applyNewPropagation, interactionsCallback };
}
