/**
 * A person's delete of nodes says so, with Undo: "Deleted "Park area"".
 *
 * Undo puts the version before the delete back, in the history the dataflow
 * has. On a canvas bound to the dataflow's doc, the doc gets back what the
 * delete took out of it, as this tab's change, for every tab, and the server
 * lists that version as put back (`history._put_back_by`). On a canvas bound
 * to no doc, the canvas takes what it held as the delete began, and the
 * browser's history goes back to the version it was on then, which the next
 * change is made from (`TrillGenerator.backTo`).
 *
 * The message is there while the canvas is as the delete left it: the next
 * change to it, by anyone, takes the message away. Undo writes back only what
 * the delete changed, so what someone changes in the same moment stays.
 *
 * Only the gestures that delete come here, a node's Delete node, in its header
 * and its menu, and the Delete key: never a cleared canvas, an agent's plan or
 * another tab's removal.
 */
import React, { useCallback, useEffect, useMemo, useRef } from "react";
import type { Edge, Node } from "reactflow";

import { nodeLabel } from "../../components/scenarios/scenarioLabels";
import { TrillGenerator } from "../../TrillGenerator";
import { subscribeToCodeEdits } from "../../utils/references/codeEdits";
import { same } from "../collab/docMapping";
import { useOnceDrawn } from "./agentDockAfterRemovals";
import type { DataflowDocBridge, LoadedDataflow } from "./useDataflowDoc";

type Fields = Record<string, any>;

/** What a delete's gesture tells as it goes. */
export interface DeleteWatch {
    /** A delete begins: nothing has left the canvas yet. */
    begins(): void;
    /** It takes these nodes out: once it has, the message says so and offers
     *  Undo. */
    takesOut(nodeIds: readonly string[]): void;
}

/** The dataflow as a delete found it. */
interface Found {
    dataflow: Fields;
    /** The version the browser's history was on, on a canvas bound to no doc. */
    version: string;
}

/** A delete whose message is up. */
interface Offer extends Found {
    /** The dataflow as the delete left it. */
    left: Fields;
    load: LoadedDataflow | null;
    bound: boolean;
    /** How many changes the doc had taken when it was last looked at. */
    seen: number;
    takeDown: () => void;
}

/** What the message says of the nodes a delete took out. */
export function deletedMessage(nodes: readonly Node[]): string {
    return nodes.length === 1 ? `Deleted "${nodeLabel(nodes[0], nodes[0].id)}"` : `Deleted ${nodes.length} nodes`;
}

/** What of *dataflow* the canvas draws: its nodes, connections and scenarios.
 *  The selections a node holds are left out: a view writes them by itself as
 *  it draws again, as one below a deleted node does. */
function drawnOf(dataflow: Fields): Fields {
    return {
        nodes: ((dataflow.nodes ?? []) as Fields[]).map((node) => {
            if (!node.metadata) return node;
            const { selections, sharedSelections, ...metadata } = node.metadata;
            const { metadata: _all, ...rest } = node;
            return Object.keys(metadata).length > 0 ? { ...rest, metadata } : rest;
        }),
        edges: dataflow.edges ?? [],
        scenarios: dataflow.scenarios ?? [],
        scenarioSets: dataflow.scenarioSets ?? [],
    };
}

/** Whether the canvas draws *now* otherwise than *left*. */
export function changedSince(left: Fields, now: Fields): boolean {
    return !same(drawnOf(left), drawnOf(now));
}

/** What a delete found, *before*, once *now* says the dataflow it *left* in a
 *  way of its own: the canvas's leaves out what only the server writes, its
 *  packages and datasets among it. Each entry the delete changed is as
 *  *before* has it, and everything else as *now* does. */
export function foundOn(now: Fields, before: Fields, left: Fields): Fields {
    const out: Fields = { ...now };
    for (const list of ["nodes", "edges", "scenarios", "scenarioSets"]) {
        if (!before[list]) continue;
        const byId = (dataflow: Fields) => new Map(((dataflow[list] ?? []) as Fields[]).map((entry) => [entry.id, entry]));
        const was = byId(left);
        const held = byId(now);
        out[list] = (before[list] as Fields[]).map((entry) => (
            held.has(entry.id) && was.has(entry.id) && same(entry, was.get(entry.id)) ? held.get(entry.id) : entry
        ));
    }
    return out;
}

export function useUndoDelete({
    bridge, nodes, edges, scenarios, scenarioSets, boundTo, loadedDataflowRef, showToast, markDirty,
}: {
    bridge: Pick<DataflowDocBridge, "bound" | "dataflowNow" | "aroundRemoval" | "takeBack" | "changes">;
    nodes: Node[];
    edges: Edge[];
    scenarios: unknown;
    scenarioSets: unknown;
    /** The doc the canvas is bound to. */
    boundTo: unknown;
    loadedDataflowRef: React.MutableRefObject<LoadedDataflow | null>;
    showToast: (message: string, variant?: any, options?: any) => (() => void) | void;
    markDirty: () => void;
}): DeleteWatch {
    const latest = useRef({ bridge, nodes, showToast, markDirty });
    latest.current = { bridge, nodes, showToast, markDirty };
    const foundRef = useRef<Found | null>(null);
    const offerRef = useRef<Offer | null>(null);
    const onceDrawn = useOnceDrawn();

    const withdraw = useCallback(() => {
        const offer = offerRef.current;
        offerRef.current = null;
        offer?.takeDown();
    }, []);

    /** Take the message away once the canvas is not as the delete left it. */
    const look = useCallback(() => {
        const offer = offerRef.current;
        if (!offer) return;
        const now = latest.current.bridge;
        const load = loadedDataflowRef.current;
        // A dataflow made from this canvas, as its first Play makes one, is
        // the same canvas; any other load is another one.
        if (load !== offer.load && !load?.canvas) {
            withdraw();
            return;
        }
        if (now.bound() !== offer.bound) {
            if (offer.bound) {
                withdraw();
                return;
            }
            // Just saved, and bound to its doc.
            const left = now.dataflowNow();
            Object.assign(offer, {
                bound: true, load, seen: now.changes(), left, dataflow: foundOn(left, offer.dataflow, offer.left),
            });
            return;
        }
        if (offer.bound && offer.seen === now.changes()) return;
        offer.seen = now.changes();
        if (changedSince(offer.left, now.dataflowNow())) withdraw();
    }, [loadedDataflowRef, withdraw]);

    useEffect(look, [look, nodes, edges, scenarios, scenarioSets, boundTo]);
    // What is typed reaches a node's data with no new node.
    useEffect(() => subscribeToCodeEdits(look), [look]);
    useEffect(() => withdraw, [withdraw]);

    const undo = useCallback((offer: Offer) => {
        if (offerRef.current !== offer) return;
        offerRef.current = null;
        const { bridge: now, markDirty: changed } = latest.current;
        now.takeBack(offer.left, offer.dataflow);
        if (!now.bound()) TrillGenerator.backTo(offer.version);
        changed();
    }, []);

    /** Say *message*, and offer to undo the delete that made *left* of what it found. */
    const offers = useCallback((message: string, found: Found, left: Fields, bound: boolean) => {
        const { bridge: now, showToast: say } = latest.current;
        const offer: Offer = {
            ...found, left, bound, load: loadedDataflowRef.current, seen: now.changes(), takeDown: () => undefined,
        };
        offerRef.current = offer;
        const takeDown = say(message, "info", {
            stay: true,
            action: { label: "Undo", onClick: () => undo(offer) },
        });
        if (takeDown) offer.takeDown = takeDown;
    }, [loadedDataflowRef, undo]);

    const begins = useCallback(() => {
        const { bridge: now } = latest.current;
        // A bound canvas's delete is told by its write into the doc, below.
        if (foundRef.current || now.bound()) return;
        foundRef.current = { dataflow: now.dataflowNow(), version: TrillGenerator.latestTrill };
        // A gesture is one task: the next one finds the canvas as it is then.
        queueMicrotask(() => {
            foundRef.current = null;
        });
    }, []);

    const takesOut = useCallback((nodeIds: readonly string[]) => {
        const ids = new Set(nodeIds);
        const gone = latest.current.nodes.filter((node) => ids.has(node.id));
        withdraw();
        if (gone.length === 0) return;
        const message = deletedMessage(gone);
        if (latest.current.bridge.bound()) {
            latest.current.bridge.aroundRemoval(nodeIds, (dataflow, left) => offers(message, { dataflow, version: "" }, left, true));
            return;
        }
        begins();
        const found = foundRef.current!;
        // One person's canvas, which nobody else changes meanwhile.
        onceDrawn(() => {
            const { bridge: now } = latest.current;
            if (!now.bound()) offers(message, found, now.dataflowNow(), false);
        });
    }, [begins, offers, onceDrawn, withdraw]);

    return useMemo(() => ({ begins, takesOut }), [begins, takesOut]);
}
