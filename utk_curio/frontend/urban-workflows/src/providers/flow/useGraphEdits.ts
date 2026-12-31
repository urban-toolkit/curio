// Editing the graph: a node's content, adding a node, deleting nodes and
// edges, and pushing a node's output to the nodes it feeds.
import React, { useCallback } from "react";
import type { Edge, Node, NodeChange, ReactFlowInstance } from "reactflow";
import { NodeType } from "../../constants";
import { TrillGenerator } from "../../TrillGenerator";
import { isMapEditorNodeType, runsJavaScript } from "../../registry/declaredNodes";
import {
    ensureSlotArrays,
    inputSlotOf,
    setSlot,
    slotsFedBy,
    portsFedBy,
    withPortValues,
    wiredInputSlots,
    nodeInputFromPorts,
    nodeInputFromSlots,
    compactedHandles,
    withoutSlot,
} from "../../utils/inputSlots";
import { editsWithoutInputs } from "../../utils/editFeatures/editFeatures";
import { renumberInputReferences, renumberPicks } from "../../utils/references/codeReferences";
import type { FollowedText } from "../../utils/references/followedNames";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { mayHoldSeveral, normalizeFlowInput } from "../../utils/flowOutputRef";
import { markSelectionEcho, SelectionEchoOptions } from "../../utils/selectionEcho";
import { markOnlyShown, markRestored, unmarkedCopy } from "../../utils/restoredInput";
import { nodeCodeWriter, writtenCode } from "../../utils/nodeCodeWriters";
import { nodeCode } from "../../utils/editFeatures/mapLayerEdits";
import { isInteractionEdge } from "../../contracts/interactionEdges";
import type { IOutput } from "./flowTypes";
import { followedOnCanvas, textOf } from "./followedOnCanvas";
import { nodeGrowsInputs, nodeHasSeveralPorts } from "./growingInputs";

/** A growing node's data with *value* from *sourceId* in each of *slots*. */
function withSlotValues(node: Node, slots: number[], value: unknown, sourceId: string, edges: any[]): Node {
    const { inputList, sourceList } = ensureSlotArrays(node.data.inputSlots, node.data.sourceSlots);
    for (const slot of slots) setSlot(inputList, sourceList, slot, value, sourceId);
    const wired = Array.from(new Set([...wiredInputSlots(edges, node.id), ...slots])).sort((a, b) => a - b);
    return {
        ...node,
        data: { ...node.data, inputSlots: inputList, sourceSlots: sourceList, input: nodeInputFromSlots(inputList, wired) },
    };
}

/** A growing node without what the *deleted* connections handed it, which
 *  another tab or the server took out: their circles are empty, and each other
 *  circle keeps what it holds. The server, for an agent or a program, moves no
 *  connection. A tab that deletes one moves those below it up
 *  (`closeUpCircles`), and the doc brings each of them as one that went from
 *  its old circle, among *deleted*, and one that comes on its new one, which
 *  hands its value over there. *remaining* are the connections the canvas
 *  holds without them. */
function withoutCircles(node: Node, deleted: Edge[], remaining: Edge[]): Node {
    const emptied = deleted.map((e) => inputSlotOf(e.targetHandle)).filter((s) => s >= 0);
    if (emptied.length === 0) return node;
    const { inputList, sourceList } = ensureSlotArrays(node.data?.inputSlots, node.data?.sourceSlots);
    for (const slot of emptied) setSlot(inputList, sourceList, slot, undefined, undefined);
    const input = nodeInputFromSlots(inputList, wiredInputSlots(remaining, node.id));
    return { ...node, data: { ...node.data, inputSlots: inputList, sourceSlots: sourceList, input } };
}

/** *node* without the inputs the *deleted* connections into it handed it.
 *  *remaining* are the connections the canvas holds without them: a node with
 *  several ports reads what its other ports still hold, each on its circle. */
function withoutInputs(node: Node, deleted: Edge[], remaining: Edge[]): Node {
    const data = { ...node.data, input: "", source: "" };
    if (nodeHasSeveralPorts(node)) {
        data.portInputs = withPortValues(node.data.portInputs, deleted.map((e) => e.targetHandle ?? "in"), "");
        data.input = nodeInputFromPorts(data.portInputs, wiredInputSlots(remaining, node.id));
    }
    return { ...node, data };
}

/** *node*'s data once the names in its texts followed (*text*, followedOnCanvas), for its editor too. */
const writtenText = (node: Node, { code, widgets }: FollowedText = {}) => ({
    ...(code === undefined ? {} : { code, ...writtenCode(code, textOf(node)) }),
    ...(widgets === undefined ? {} : { widgets }),
});

/** *ids*, nodes, each before those that stand above it along *edges*. */
function belowFirst(ids: string[], edges: readonly Edge[]): string[] {
    const below = (id: string, seen = new Set<string>()): Set<string> => {
        for (const edge of edges) {
            if (edge.source === id && !isInteractionEdge(edge) && !seen.has(edge.target)) below(edge.target, seen.add(edge.target));
        }
        return seen;
    };
    return ids.map((id) => ({ id, count: below(id).size })).sort((one, other) => one.count - other.count).map(({ id }) => id);
}

/** What an agent's applied code asks of the dataflow's doc the canvas is
 *  bound to (`useDataflowDoc`). */
export interface AppliedCodeDoc {
    /** Whether the canvas is bound to the doc. */
    bound(): boolean;
}

export function useGraphEdits({
    setNodes, setEdges, reactFlow, workflowNameRef, outputsRef, markNodeStaleRef, setOutputs,
    agentEditProv, markDirtyRef, codeDocRef,
}: {
    setNodes: React.Dispatch<React.SetStateAction<Node[]>>;
    setEdges: React.Dispatch<React.SetStateAction<Edge[]>>;
    reactFlow: ReactFlowInstance;
    workflowNameRef: React.MutableRefObject<string>;
    outputsRef: React.MutableRefObject<IOutput[]>;
    markNodeStaleRef: React.MutableRefObject<(nodeId: string) => void>;
    setOutputs: (fnOrValue: ((prev: IOutput[]) => IOutput[]) | IOutput[]) => void;
    /**
     * Files an agent's applied change to a node with no writer of its own in
     * its Provenance drawer (ProvenanceProvider's `agentEditProv`), which
     * FlowProvider passes.
     */
    agentEditProv?: (nodeId: string, code: string, agent: string, before?: string) => void;
    /** Leaves the dataflow Unsaved, so the next save writes what changed: an entry filed here among it. */
    markDirtyRef?: React.MutableRefObject<() => void>;
    /**
     * The dataflow's doc this canvas is bound to (`useDataflowDoc`): an
     * agent's applied code is already the doc's there, written by the server.
     */
    codeDocRef?: React.MutableRefObject<AppliedCodeDoc | null>;
}) {
    // The bridge's content path (dev/51): both fields, one provider-state
    // update — ``defaultCode`` drives the Monaco editor's value and ``code``
    // is what TrillGenerator serializes on save. The change is an entry of
    // the node's Provenance drawer named after *author*, the agent that wrote
    // the code. A node whose code is its state (a Map Editor node) takes it
    // through its own writer, as its own changes are made; any other node
    // takes the code as it is, and the change is filed as that writer files
    // it: an edit holding the code it left and the code it replaced, with the
    // dataflow left Unsaved, so the next save keeps the entry where an agent
    // reads it; nothing when the code stays as it was.
    const applyNodeContent = useCallback(
        (nodeId: string, content: string, author?: string) => {
            const label = author || "Agent";
            // On a canvas bound to the dataflow's doc, the server wrote the
            // agent's code into the doc, which brings it to every tab, this
            // one too, and recorded the change in the dataflow's history:
            // written here as well, the two writes of one text would merge
            // into two copies.
            if (codeDocRef?.current?.bound()) return;
            const writer = nodeCodeWriter(nodeId);
            if (writer) {
                writer(content, label);
                return;
            }
            const live = reactFlow.getNodes().find((n) => n.id === nodeId);
            const written = writtenCode(content);
            setNodes((nds: Node[]) =>
                nds.map((n) =>
                    n.id === nodeId
                        ? { ...n, data: { ...n.data, code: content, ...written } }
                        : n,
                ),
            );
            if (!live) return;
            const before = nodeCode(live.data);
            if (content === before) return;
            agentEditProv?.(nodeId, content, label, before);
            markDirtyRef?.current();
        },
        [setNodes, reactFlow, agentEditProv, markDirtyRef, codeDocRef],
    );

    const addNode = useCallback(
        (node: Node, customWorkflowName?: string, provenance?: boolean) => {
            console.log("add node");
            // A node the canvas holds already is not added again: the doc and
            // an agent's apply can both bring one before the canvas renders.
            setNodes((prev: any) => (prev.some((n: Node) => n.id === node.id) ? prev : prev.concat(node)));

            if (provenance) {
                TrillGenerator.addNewVersionProvenance(
                    [...reactFlow.getNodes(), node],
                    reactFlow.getEdges(),
                    workflowNameRef.current, "", "Node added"
                );
            }
        },
        [setNodes]
    );

    /**
     * Push a source node's cached output to every direct downstream consumer.
     *
     * *edgesOverride* names the graph to read instead of React Flow's store.
     * The store is written from an effect, so right after a load it is still a
     * render behind and reports no edges at all; a restore that read it then
     * silently reached nobody. On the canvas that showed up as nodes waiting for
     * a Play, which hid it. The dashboard has no Play, so the caller passes the
     * edges the load just built.
     *
     * *options* say what the delivery is, beside its value: a selection coming
     * back (utils/selectionEcho), or what a load restored or is only shown here
     * (utils/restoredInput).
     */
    const propagateDownstreamInputs = (
        sourceId: string,
        rawOutput: unknown,
        edgesOverride?: readonly { source?: unknown; target?: unknown; sourceHandle?: unknown; targetHandle?: unknown }[],
        options?: SelectionEchoOptions & { restored?: boolean; onlyShown?: boolean },
    ) => {
        const currentEdges = (edgesOverride ?? reactFlow.getEdges()) as any[];
        const nodesAffected: string[] = [];
        for (const edge of currentEdges) {
            if (isInteractionEdge(edge)) continue;
            if (sourceId == edge.source) {
                nodesAffected.push(edge.target);
            }
        }
        if (!nodesAffected.length) return;

        const normalized = normalizeFlowInput(rawOutput);
        const inputPayload = normalized === "" ? "" : normalized;
        // Tag this delivery, not the output: normalizeFlowInput returns a fresh
        // object, so the cached output a later connection reads stays untagged
        // and draws like any new input.
        if (options?.selectionEcho && inputPayload !== "") markSelectionEcho(inputPayload, options.selectionSource);
        if (options?.restored) markRestored(inputPayload);
        if (options?.onlyShown) markOnlyShown(inputPayload);

        setNodes((nds: any) =>
            nds.map((node: any) => {
                if (!nodesAffected.includes(node.id)) return node;

                if (nodeGrowsInputs(node)) {
                    // Every circle this source feeds; the node reads them as one
                    // value once every wired circle holds one.
                    const prior = ensureSlotArrays(node.data.inputSlots, node.data.sourceSlots).sourceList;
                    const slots = slotsFedBy(currentEdges, node.id, sourceId, prior);
                    return withSlotValues(node, slots, inputPayload, sourceId, currentEdges);
                }

                const data = inputPayload === ""
                    ? { ...node.data, input: "", source: "" }
                    : { ...node.data, input: inputPayload, source: sourceId };
                // `input` names only the latest arrival: two that land in one
                // render leave it the second. A node with several ports reads
                // what each of them holds, each on its circle.
                if (nodeHasSeveralPorts(node)) {
                    data.portInputs = withPortValues(node.data.portInputs, portsFedBy(currentEdges, node.id, sourceId), inputPayload);
                    data.input = nodeInputFromPorts(data.portInputs, wiredInputSlots(currentEdges, node.id));
                }
                return { ...node, data };
            })
        );
    };

    /**
     * Hand *outId*'s output to *inId* alone, along a new edge: the one hand-over
     * a new connection makes. *edges* is the graph the edge joins, which tells
     * a node with several circles which of them are wired; the new edge is not
     * in it yet, and its circle counts as wired. *onlyShown*: nobody drew that
     * edge here (utils/restoredInput).
     */
    const applyOutput = (
        inNodeType: NodeType,
        inId: string,
        outId: string,
        sourceHandle: string,
        targetHandle: string,
        edges: Edge[],
        onlyShown = false,
    ) => {
        if (isInteractionEdge({ sourceHandle, targetHandle })) return;

        // Why: previously this read `outputs` via a side effect inside a
        // setOutputs reducer. React Flow's setNodes (zustand) flushes its
        // reducer immediately, but React's useState setOutputs queues its
        // reducer for later — so setNodes ran first with `output = ""` and
        // wrote an empty data.input, then setOutputs ran and mutated
        // `output` after no one was reading it. Read synchronously from
        // outputsRef instead.
        const entry = outputsRef.current.find((opt: any) => opt.nodeId === outId);
        const raw = entry?.output;
        const normalized =
            raw != null && raw !== "" ? unmarkedCopy(normalizeFlowInput(raw)) : "";
        if (onlyShown) markOnlyShown(normalized);

        setNodes((nds: any) =>
            nds.map((node: any) => {
                if (node.id !== inId) return node;

                if (nodeGrowsInputs(node)) {
                    const slot = inputSlotOf(targetHandle);
                    return slot >= 0 ? withSlotValues(node, [slot], normalized, outId, edges) : node;
                }

                const data = { ...node.data, input: normalized, source: outId };
                if (nodeHasSeveralPorts(node)) {
                    data.portInputs = withPortValues(node.data.portInputs, [targetHandle ?? "in"], normalized);
                    // The new edge is not in *edges* yet: its circle counts as wired.
                    const slot = inputSlotOf(targetHandle);
                    const wired = Array.from(new Set([...wiredInputSlots(edges, node.id), ...(slot >= 0 ? [slot] : [])]))
                        .sort((a, b) => a - b);
                    data.input = nodeInputFromPorts(data.portInputs, wired);
                }
                return { ...node, data };
            })
        );
    };

    /**
     * The circles of growing nodes close up after some of their edges were
     * deleted (*growing*, each node's): each surviving edge moves up one circle
     * per deleted circle above it, the values move with it, and all that names
     * an input by its circle follows it: the chips in the node's code or
     * document, the input that picks a dataset widget's dataset, and the layers
     * a Map Editor's edits are on. So do the names that count its inputs, typed
     * in its own document or in the texts of the nodes below it, through Data
     * Pools, views and Map Editors (utils/references/followedNames). A deleted
     * input's become `[!! input_? !!]`, and `input_?` where no chip stands.
     * Other tabs get the moved edges and the new names through the dataflow's
     * doc, in one change; they never rewrite on their own, so each changes once.
     */
    const closeUpCircles = (growing: Map<string, Edge[]>, deletedIds: Set<string>) => {
        const nodes = reactFlow.getNodes();
        const all = reactFlow.getEdges();
        const followed = followedOnCanvas(nodes, all);
        const closedUp = new Map<string, { inputSlots: unknown[]; sourceSlots: unknown[]; input: unknown; closed: number[] }>();
        // One node after another, so a text below two of them follows both, and
        // each before those above it, whose inputs its names count until then.
        let edges = all.filter((e) => !deletedIds.has(e.id) || growing.has(e.target));
        belowFirst([...growing.keys()], all).forEach((id) => {
            const target = nodes.find((node) => node.id === id);
            const removed = growing.get(id)!
                .map((e) => inputSlotOf(e.targetHandle))
                .filter((s) => s >= 0)
                .sort((a, b) => b - a);
            if (!target || removed.length === 0) return;
            const survivors = edges.filter((e) => e.target !== id || !deletedIds.has(e.id));
            const after = removed.reduce((left, slot) => {
                const moved = compactedHandles(left, id, slot);
                return left.map((e) => (moved.has(e.id) ? { ...e, targetHandle: moved.get(e.id) } : e));
            }, survivors);

            const code = followed.texts.get(id)?.code ?? textOf(target);
            const type = getUnversionedFlowNodeType(target);
            // A spec's input names sit in its strings, which a code scan skips.
            const language = runsJavaScript(type) ? "javascript" : "python";
            // Only a deleted circle with a wired circle below it moves inputs, so
            // only its references are renumbered and become `[!! input_? !!]`. One
            // below every wired circle (a node's only input, or its last) moves
            // nothing: its references stay as written, and the next edge into that
            // circle is read by them.
            const closed = removed.filter((slot) => slot < Math.max(-1, ...wiredInputSlots(survivors, id)));
            let inputSlots: unknown[] = target.data?.inputSlots ?? [];
            let sourceSlots: unknown[] = target.data?.sourceSlots ?? [];
            for (const slot of removed) {
                inputSlots = withoutSlot(inputSlots, slot);
                sourceSlots = withoutSlot(sourceSlots, slot);
            }
            const rewritten = (isMapEditorNodeType(type) ? editsWithoutInputs(code, closed, mayHoldSeveral(inputSlots[0])) : null)
                ?? closed.reduce((text, slot) => renumberInputReferences(text, slot, language), code);
            followed.step(edges, after, { id, code: rewritten });
            closedUp.set(id, { inputSlots, sourceSlots, input: nodeInputFromSlots(inputSlots, wiredInputSlots(after, id)), closed });
            edges = after;
        });

        const was = new Map(all.map((e) => [e.id, e.targetHandle]));
        const moved = new Map(edges.filter((e) => e.targetHandle !== was.get(e.id)).map((e) => [e.id, e.targetHandle]));
        if (moved.size > 0) {
            setEdges((eds) => eds.map((e) => (moved.has(e.id) ? { ...e, targetHandle: moved.get(e.id) } : e)));
        }
        setNodes((nds) =>
            nds.map((node) => {
                const circles = closedUp.get(node.id);
                const text = followed.texts.get(node.id);
                if (!circles && !text) return node;
                const { closed = [], ...inputs } = circles ?? {};
                // Read here: its editor writes a widget's value in place.
                const held: unknown = node.data.widgets;
                const picks = closed.reduce(renumberPicks, held);
                const widgets = picks === held ? {} : { widgets: picks };
                return { ...node, data: { ...node.data, ...inputs, ...widgets, ...writtenText(node, text) } };
            }),
        );
    };

    /** Have the names follow a connection somebody drew, *drawn*, on a circle
     *  above others', which an agent or a program left empty: those after it
     *  count one input more, or as many tables as it brings. */
    const followConnection = (edges: Edge[], drawn: Edge) => {
        const output = outputsRef.current.find((opt) => opt.nodeId === drawn.source)?.output;
        const followed = followedOnCanvas(reactFlow.getNodes(), [...edges, drawn], new Map([[drawn.id, normalizeFlowInput(output)]]));
        followed.step(edges, [...edges, drawn]);
        if (followed.texts.size === 0) return;
        setNodes((nds) => nds.map((node) => (
            followed.texts.has(node.id)
                ? { ...node, data: { ...node.data, ...writtenText(node, followed.texts.get(node.id)) } }
                : node
        )));
    };

    /** Remove connections. Another tab's removals (*remote*) reach each
     *  target in one keyed update, which reads the target as the canvas will
     *  hold it, so one an earlier change added that the canvas has not drawn
     *  yet loses them too; the history has them from whoever made them.
     *  *remaining* are the connections the canvas holds without them (by
     *  default React Flow's). */
    const onEdgesDelete = useCallback(
        (connections: Edge[], options?: { remote?: boolean; remaining?: Edge[] }) => {
            const deletedIds = new Set(connections.map((c) => c.id));
            const growing = new Map<string, Edge[]>();
            const remote = new Map<string, Edge[]>();
            for (const connection of connections) {
                const resetInput = connection.target;
                markNodeStaleRef.current(connection.target);

                // An interaction edge leaves no version and resets no input:
                // it carries selections, never data. onConnect joins an
                // interaction handle to an interaction handle alone, so an
                // edge has one at both ends or at neither.
                if (!isInteractionEdge(connection)) {
                    if (options?.remote) {
                        remote.set(connection.target, [...(remote.get(connection.target) ?? []), connection]);
                        continue;
                    }
                    TrillGenerator.addNewVersionProvenance(
                        reactFlow.getNodes(),
                        reactFlow.getEdges().filter((e: Edge) => e.id !== connection.id),
                        workflowNameRef.current, "", "Connection deleted"
                    );
                    const targetNode = reactFlow.getNode(connection.target) as Node;
                    if (nodeGrowsInputs(targetNode)) {
                        growing.set(connection.target, [...(growing.get(connection.target) ?? []), connection]);
                        continue;
                    }
                    const remaining = reactFlow.getEdges().filter((e: Edge) => !deletedIds.has(e.id));
                    setNodes((nds: any) =>
                        nds.map((node: any) => (node.id === resetInput ? withoutInputs(node, [connection], remaining) : node))
                    );
                }
            }
            if (remote.size > 0) {
                const remaining = options?.remaining ?? reactFlow.getEdges().filter((e) => !deletedIds.has(e.id));
                setNodes((nds: any) =>
                    nds.map((node: any) => {
                        const deleted = remote.get(node.id);
                        if (!deleted) return node;
                        return nodeGrowsInputs(node) ? withoutCircles(node, deleted, remaining) : withoutInputs(node, deleted, remaining);
                    })
                );
            }
            if (growing.size > 0) closeUpCircles(growing, deletedIds);
        },
        [setNodes, setEdges]
    );

    const onNodesDelete = useCallback(
        (changes: NodeChange[]) => {
            setOutputs((opts: any) =>
                opts.filter((opt: any) => {
                    for (const change of changes) {
                        if (change.type === "remove" && 'id' in change) {
                            if (opt.nodeId === change.id) {
                                // node was removed
                                return false;
                            }
                        }
                    }
                    return true;
                })
            );

            for (const change of changes) {
                if (change.type === "remove" && 'id' in change) {
                    const node = reactFlow.getNode(change.id) as Node;
                    if (node) {
                        TrillGenerator.addNewVersionProvenance(
                            reactFlow.getNodes().filter((n: Node) => n.id !== change.id),
                            reactFlow.getEdges(),
                            workflowNameRef.current, "", "Node deleted"
                        );
                    }
                }
            }
        },
        [setOutputs, reactFlow]
    );

    return { applyNodeContent, addNode, propagateDownstreamInputs, applyOutput, followConnection, onEdgesDelete, onNodesDelete };
}
