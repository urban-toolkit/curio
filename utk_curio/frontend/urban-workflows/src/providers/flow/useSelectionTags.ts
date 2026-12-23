// Selection tags (#662): a node's code reads a view's selection as
// `[!! selection name !!]`, the ids of the rows it picks. The node holds the
// ids (data.selections, saved at metadata.selections), so every run reads the
// same ones. A new selection in the view writes new ids into every tag on it,
// and the nodes holding them go stale: their run key covers the ids. A view
// drawn again without the selection its tags hold empties them (#884,
// clearViewTags); one that puts some of it back, the tiles selected on a map,
// leaves the tags that hold it. An agent's selection a view shows writes them
// only in the tab that asked for it, once (writeAgentSelectionTags). In a
// shared dataflow each tag names the tab whose selection wrote it, and a view
// drawn again leaves a tag another person's tab in the dataflow's room wrote
// (keptOnRedraw).
import React, { useCallback, useEffect, useRef } from "react";
import type { Node, ReactFlowInstance } from "reactflow";
import type { TagRead } from "./flowContextTypes";
import type { IInteraction } from "./flowTypes";
import {
    changesSelection,
    isDrawnAgainReport,
    normalizeSelections,
    sameState,
    withState,
    writtenBy,
    type SelectionState,
    type SelectionTag,
} from "../../utils/references/selectionTags";
import {
    forgetViewSelection,
    isOutdatedReport,
    latestViewSelection,
    recordViewSelection,
    selectionStateOf,
    type ViewDetails,
} from "../../utils/references/viewSelections";
import {
    agentChangeShown,
    agentChangeWasShown,
    agentSelectionOf,
    awaitAgentSelection,
    isAgentReport,
    withoutAgentSelection,
} from "../../utils/references/agentSelections";
import { agentHolding, writesDoc, type RoomRole } from "../collab/participants";

/**
 * The dataflow's room as a tab's redraw reads it: the tab's id there (its
 * presence's client id), none before it has one; whether the room has told
 * it who is in it, as it does before it answers the tab's sync; the account
 * the tab is signed in as; and the presence of each tab in the room, by id.
 */
export interface SelectionTagRoom {
    tab: number | null;
    synced: boolean;
    account: number | null;
    presence: ReadonlyMap<number, unknown>;
}

/**
 * Whether a view drawn again in a tab of *room* leaves *tag* as it is: the tab
 * the tag names is another person's tab in the room, one that writes the
 * dataflow (the owner's or an editor's) under another account than this
 * tab's. Before the room has told this tab who is in it, any tab but this one
 * counts. Any other tag is emptied, or written again, as #884 does: on a
 * canvas no room holds (*room* null), and a tag that names no tab, this tab,
 * a tab that left, a tab of this tab's own account, an agent's or a
 * watcher's.
 */
export function keptOnRedraw(tag: SelectionTag, room: SelectionTagRoom | null): boolean {
    if (room === null || tag.tab === undefined || tag.tab === room.tab) return false;
    if (!room.synced) return true;
    const state = room.presence.get(tag.tab);
    const user = state && typeof state === "object" ? (state as { user?: unknown }).user : undefined;
    if (!user || typeof user !== "object" || agentHolding(user) !== null) return false;
    const { role, user_id: account } = user as { role?: RoomRole | null; user_id?: unknown };
    return writesDoc(role) && typeof account === "number" && room.account !== null && account !== room.account;
}

/** What a view drawn again before its tab's room told it who is in it waits
 * with: the selection it put back, or, when it emptied its tags, the reads
 * (`tagReadKey`) of those whose selection it put back all the same. */
type WaitingView = { putBack: unknown } | { kept: ReadonlySet<string> };

/** How the tab that asked for an agent's selection, pressed its Undo or its
 * Clear waits for its view to show what the dataflow holds after it: a look
 * every 100 ms, 50 at most. */
export const AGENT_TAGS_POLL_MS = 100;
export const AGENT_TAGS_LOOKS = 50;

type NodeLike = { id: string; data?: any };

/**
 * What a tag reads its view by: the view of its node it names, if any (an
 * Autark node of several views), and its column. Tags that read alike hold
 * the same ids.
 */
export function tagReadKey(view: string | undefined, column: string): string {
    return JSON.stringify([view ?? null, column]);
}

/** What the tags among *nodes* read the view *viewId* by: each tag's view of it and its column, each once. */
export function tagReadsOn(nodes: readonly NodeLike[], viewId: string): TagRead[] {
    const reads = new Map<string, TagRead>();
    for (const node of nodes) {
        for (const tag of normalizeSelections(node.data?.selections)) {
            if (tag.node === viewId) reads.set(tagReadKey(tag.view, tag.column), { view: tag.view, column: tag.column });
        }
    }
    return [...reads.values()];
}

/** The columns the tags among *nodes* read the view *viewId* by. */
export function tagColumnsOn(nodes: readonly NodeLike[], viewId: string): string[] {
    return [...new Set(tagReadsOn(nodes, viewId).map(({ column }) => column))];
}

/**
 * *selections* (one node's `data.selections`) with each tag on the view
 * *viewId* holding what *states* says for what it reads (`tagReadKey`), as
 * *write* writes it, or null when no tag holds anything new.
 */
export function withViewStates(
    selections: unknown,
    viewId: string,
    states: ReadonlyMap<string, SelectionState>,
    write: (tag: SelectionTag, state: SelectionState) => SelectionTag = withState,
): SelectionTag[] | null {
    const tags = normalizeSelections(selections);
    let changed = false;
    const next = tags.map((tag) => {
        const state = tag.node === viewId ? states.get(tagReadKey(tag.view, tag.column)) : undefined;
        if (state === undefined) return tag;
        const updated = write(tag, state);
        if (sameState(tag, updated)) return tag;
        changed = true;
        return updated;
    });
    return changed ? next : null;
}

/** What the selection *details* of the view *viewId* hold for what each tag
 * among *nodes* reads of it (`tagReadKey`): its view of it, and its column.
 * A view that holds no rows yet gives none. */
export async function viewStates(
    nodes: readonly NodeLike[],
    viewId: string,
    details: ViewDetails,
): Promise<Map<string, SelectionState>> {
    const states = new Map<string, SelectionState>();
    for (const { view, column } of tagReadsOn(nodes, viewId)) {
        const state = await selectionStateOf(viewId, column, details, view);
        if (state !== null) states.set(tagReadKey(view, column), state);
    }
    return states;
}

export function useSelectionTags({
    interactions, reactFlow, setNodes, markNodeStaleRef, markDirtyRef, room,
}: {
    interactions: IInteraction[];
    reactFlow: ReactFlowInstance;
    setNodes: React.Dispatch<React.SetStateAction<Node[]>>;
    markNodeStaleRef: React.MutableRefObject<(nodeId: string) => void>;
    markDirtyRef: React.MutableRefObject<() => void>;
    /** The dataflow's room as this tab is in it, when a redraw or a write
     * reads it; none, or null, on a canvas no room holds. */
    room?: () => SelectionTagRoom | null;
}) {
    // The selection last read for each view, and how many were asked for: a
    // brush reports at every move, and only the last one's ids are kept.
    const seen = useRef(new Map<string, unknown>());
    const asked = useRef(new Map<string, number>());
    // Every report read.
    const read = useRef(new WeakSet<object>());
    // The views drawn again since their selection was last read, which they
    // no longer show.
    const drawnAgain = useRef(new Set<string>());
    // What each view drawn again since shows, told as it put it back, until a
    // report of the view is read: of several told at once, the last alone is.
    const shows = useRef(new Map<string, object>());
    // The views drawn again before this tab's room had told it who is in it,
    // whose tags naming another tab wait for that.
    const waiting = useRef(new Map<string, WaitingView>());
    const roomRef = useRef(room);
    roomRef.current = room;

    /** Write the tags on the view *viewId* from the selection *details* it
     * holds; the nodes holding a tag whose ids changed go stale. A person's
     * selection, or an agent's in the tab that asked for it, names this tab
     * in each tag whose ids it changes. What a view drawn again put back from
     * its tags (*putBack*) names no tab anew, and leaves a tag another
     * person's tab wrote (keptOnRedraw); before the room has told this tab who
     * is in it, it is written again once the room has. */
    const writeTags = useCallback((viewId: string, details: unknown, putBack = false) => {
        if (!putBack) waiting.current.delete(viewId);
        const nodes = reactFlow.getNodes?.() ?? [];
        if (tagColumnsOn(nodes, viewId).length === 0) return;
        const turn = (asked.current.get(viewId) ?? 0) + 1;
        asked.current.set(viewId, turn);
        void viewStates(nodes, viewId, details as ViewDetails).then((states) => {
            if (asked.current.get(viewId) !== turn || states.size === 0) return;
            const here = roomRef.current?.() ?? null;
            if (putBack && here !== null && !here.synced) waiting.current.set(viewId, { putBack: details });
            else if (putBack) waiting.current.delete(viewId);
            const write = putBack
                ? (tag: SelectionTag, state: SelectionState) => (keptOnRedraw(tag, here) ? tag : withState(tag, state))
                : (tag: SelectionTag, state: SelectionState) => writtenBy(withState(tag, state), here?.tab ?? null);
            const changed = (reactFlow.getNodes?.() ?? [])
                .filter((node) => withViewStates(node.data?.selections, viewId, states, write) !== null)
                .map((node) => node.id);
            if (changed.length === 0) return;
            setNodes((nds) =>
                nds.map((node) => {
                    const next = withViewStates(node.data?.selections, viewId, states, write);
                    return next === null ? node : { ...node, data: { ...node.data, selections: next } };
                }),
            );
            changed.forEach((id) => markNodeStaleRef.current(id));
            markDirtyRef.current();
        });
    }, [reactFlow, setNodes]);

    useEffect(() => {
        for (const { nodeId: viewId, details } of interactions) {
            const previous = seen.current.get(viewId);
            if (previous === details) continue;
            seen.current.set(viewId, details);
            if (details && typeof details === "object") read.current.add(details);
            // Told by the view a new one took the place of meanwhile.
            if (isOutdatedReport(details)) continue;
            // A view drawn again shows none of what it selected before, but
            // what it put back: a report after the draw clears that alone.
            const held = drawnAgain.current.delete(viewId) ? undefined : shows.current.get(viewId) ?? previous;
            shows.current.delete(viewId);
            recordViewSelection(viewId, details);
            // An agent's selection a view put in, or the one it went back to
            // when that was taken off, writes no tag here: every tab's view
            // shows it, and only the tab that asked for it writes them, once
            // (writeAgentSelectionTags).
            if (isAgentReport(details)) continue;
            // Only a selection the user made, or cleared: a chart declaring its
            // selects as it compiles, or reporting them empty as it first
            // draws, changes nothing here. A view drawn again puts its tags'
            // selection back, which it reports marked as its draw's, or
            // empties them through clearViewTags (#884).
            if (!changesSelection(held, details)) continue;
            writeTags(viewId, details, isDrawnAgainReport(details));
        }
    }, [interactions]);

    /**
     * In the tab that asked an agent for a selection in the view *view* of
     * the node *nodeId* (the change *changeId*), pressed its Undo
     * (*undone*), or pressed the badge's Clear: once the view shows what the
     * dataflow's doc holds after it, which the doc brings in its own time, the
     * tags on the node are written from what the view shows, once, never from
     * the entry's own fields, and name this tab. After the change, the view
     * shows its selection; after an Undo, a Clear or an agent's own clear (a
     * change whose id no entry holds), what it showed before. An Undo of a
     * change the view never showed here is the Undo of an agent's clear,
     * which brings back the selection the clear took off. When the view does
     * not show it by the last look, no tag is written, but where nothing is
     * left to show.
     */
    const writeAgentSelectionTags = useCallback((nodeId: string, view: string, changeId: string, undone = false) => {
        const entryNow = () => {
            const node = (reactFlow.getNodes?.() ?? []).find((n) => n.id === nodeId);
            return agentSelectionOf(node?.data?.sharedSelections, view)?.changeId ?? null;
        };
        const shownNow = () => agentChangeShown(latestViewSelection(nodeId), view);
        const first = entryNow();
        let showedIt = first === changeId || agentChangeWasShown(nodeId, view, changeId);
        const waitIsOver = undone ? null : awaitAgentSelection(nodeId, view, changeId);
        let looks = 0;
        const look = () => {
            looks += 1;
            const entry = entryNow();
            const shown = shownNow();
            if (entry === changeId) showedIt = true;
            const cleared = entry === null && shown === null;
            const settled = undone
                ? entry !== changeId && shown === entry && (entry !== null || showedIt)
                : (entry === changeId && shown === changeId) || (first !== null && first !== changeId && cleared);
            const isLast = looks >= AGENT_TAGS_LOOKS;
            if (settled || isLast) waitIsOver?.();
            if (settled || (isLast && cleared)) {
                const details = latestViewSelection(nodeId);
                if (details) writeTags(nodeId, details);
                return;
            }
            if (!isLast) window.setTimeout(look, AGENT_TAGS_POLL_MS);
        };
        look();
    }, [reactFlow, writeTags]);

    /**
     * The badge's Clear: the agent's selection in the view *view* of the node
     * *nodeId* taken out of the dataflow, as this tab's person's change, which
     * every tab's view takes off. This tab writes the view's tags once, from
     * what it goes back to.
     */
    const clearAgentSelection = useCallback((nodeId: string, view: string) => {
        const node = (reactFlow.getNodes?.() ?? []).find((n) => n.id === nodeId);
        const entry = agentSelectionOf(node?.data?.sharedSelections, view);
        if (!entry) return;
        setNodes((nds) =>
            nds.map((n) =>
                n.id === nodeId
                    ? { ...n, data: { ...n.data, sharedSelections: withoutAgentSelection(n.data?.sharedSelections, view) } }
                    : n,
            ),
        );
        markDirtyRef.current();
        writeAgentSelectionTags(nodeId, view, entry.changeId, true);
    }, [reactFlow, setNodes, writeAgentSelectionTags]);

    /** Empty the tags on the view *viewId* but those that read it by one of
     * *kept* (`tagReadKey`), and those keptOnRedraw keeps in the room as it is
     * now; the nodes holding them go stale. Before the room has told this tab
     * who is in it, the view waits for that to empty them again, unless it
     * waits already with the selection it put back, told as *told*. */
    const emptyViewTags = useCallback((viewId: string, kept: ReadonlySet<string>, told?: unknown) => {
        const nodes = reactFlow.getNodes?.() ?? [];
        const reads = tagReadsOn(nodes, viewId).map(({ view, column }) => tagReadKey(view, column));
        if (reads.length === 0) return;
        const here = roomRef.current?.() ?? null;
        const waits = waiting.current.get(viewId);
        const holdsTold = told !== undefined && waits !== undefined && "putBack" in waits && waits.putBack === told;
        if (here === null || here.synced) waiting.current.delete(viewId);
        else if (!holdsTold) waiting.current.set(viewId, { kept });
        const empty = new Map<string, SelectionState>(reads.filter((key) => !kept.has(key)).map((key) => [key, { ids: [] }]));
        const emptied = (tag: SelectionTag, state: SelectionState) => (keptOnRedraw(tag, here) ? tag : withState(tag, state));
        const changed = nodes
            .filter((node) => withViewStates(node.data?.selections, viewId, empty, emptied) !== null)
            .map((node) => node.id);
        if (changed.length === 0) return;
        setNodes((nds) =>
            nds.map((node) => {
                const next = withViewStates(node.data?.selections, viewId, empty, emptied);
                return next === null ? node : { ...node, data: { ...node.data, selections: next } };
            }),
        );
        changed.forEach((id) => markNodeStaleRef.current(id));
        markDirtyRef.current();
    }, [reactFlow, setNodes]);

    /**
     * Empty every tag on the view *viewId*: it was drawn again without the
     * selection they hold (#884), as a Vega-Lite chart is when a brush, which
     * cannot be drawn again from ids, made it, or an Autark node after a run.
     * The nodes holding them go stale, as after a selection cleared in the
     * view; a selection read before is not written over them, and a tag added
     * now starts from none. A tag another person's tab in the dataflow's room
     * wrote stays as it is (keptOnRedraw).
     *
     * A draw that put some of the selection back, the tiles selected on an
     * Autark map, names what the tags holding it read the view by (*kept*),
     * and its report (*told*), which may be read before this or after: those
     * tags are never empty. The view shows what it told, so a tag added now
     * starts from that, and an empty report after it clears it. A run that
     * drew nothing names the tags the next one puts back: with the report the
     * view told last while it still shows that, else alone.
     */
    const clearViewTags = useCallback((viewId: string, kept: readonly TagRead[] = [], told?: unknown) => {
        const report = told && typeof told === "object" ? told : null;
        const isRead = report !== null && read.current.has(report);
        // What was read before the draw is written no more. What it told, and
        // what the view told since, is.
        if (!isRead) asked.current.set(viewId, (asked.current.get(viewId) ?? 0) + 1);
        if (report === null) {
            forgetViewSelection(viewId);
            drawnAgain.current.add(viewId);
        } else if (!isRead) {
            drawnAgain.current.delete(viewId);
            shows.current.set(viewId, report);
        }
        emptyViewTags(viewId, new Set(kept.map(({ view, column }) => tagReadKey(view, column))), told);
    }, [emptyViewTags]);

    // Once the room has told this tab who is in it, which renders the flow
    // again (its doc binding), the tags each view drawn again before then left
    // are emptied, or written from the selection the view put back, as the
    // room is now: keptOnRedraw keeps only those of another person's tab in it.
    useEffect(() => {
        if (waiting.current.size === 0) return;
        const here = roomRef.current?.() ?? null;
        if (here !== null && !here.synced) return;
        const views = [...waiting.current];
        waiting.current.clear();
        for (const [viewId, waits] of views) {
            if ("kept" in waits) emptyViewTags(viewId, waits.kept);
            else writeTags(viewId, waits.putBack, true);
        }
    });

    return { clearViewTags, writeAgentSelectionTags, clearAgentSelection };
}
