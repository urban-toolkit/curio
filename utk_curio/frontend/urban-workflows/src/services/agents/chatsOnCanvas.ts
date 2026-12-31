/**
 * The agents on the canvas whose chats hold messages, by the node or the
 * connection each is attached to. A chat goes with what it is attached to and
 * no Undo brings it back, so the canvas asks before it deletes a node that
 * takes one along (`useRemovalAsk`). The canvas stands above the provider that
 * reads the agents (`AgentAttachmentsProvider`), which tells them here.
 */
import { useSyncExternalStore } from "react";
import type { Edge } from "reactflow";

import type { AgentAttachment } from "./types";

/** The names of the agents with a chat, by the id of what they are on. */
export type ChatsByTarget = ReadonlyMap<string, readonly string[]>;

const NONE: ChatsByTarget = new Map();
let held: ChatsByTarget = NONE;
const listeners = new Set<() => void>();

function sameChats(a: ChatsByTarget, b: ChatsByTarget): boolean {
    return a.size === b.size && [...a].every(([id, names]) => names.join("\n") === b.get(id)?.join("\n"));
}

/** What the server lists (*attachments*), and what this tab holds of the
 *  chats since (*transcripts*, by attachment). */
export function chatsByTarget(
    attachments: readonly AgentAttachment[],
    transcripts: Readonly<Record<string, readonly unknown[]>>,
): ChatsByTarget {
    const chats = new Map<string, string[]>();
    for (const { attachmentId, hasMessages, name, target } of attachments) {
        const holds = transcripts[attachmentId] ? transcripts[attachmentId].length > 0 : hasMessages;
        if (!holds || !target.targetId) continue;
        chats.set(target.targetId, [...(chats.get(target.targetId) ?? []), name]);
    }
    return chats;
}

export function chatsOnCanvas(): ChatsByTarget {
    return held;
}

/** The chats of the canvas's agents now; none once its provider goes. */
export function noteChatsOnCanvas(next: ChatsByTarget = NONE): void {
    if (sameChats(held, next)) return;
    held = next;
    listeners.forEach((listener) => listener());
}

export function useChatsOnCanvas(): ChatsByTarget {
    return useSyncExternalStore(
        (listener) => {
            listeners.add(listener);
            return () => {
                listeners.delete(listener);
            };
        },
        chatsOnCanvas,
        chatsOnCanvas,
    );
}

/** The nodes a delete of which takes a chat along: its own, or that of one of
 *  its connections. */
export function nodesWithChats(chats: ChatsByTarget, edges: readonly Edge[]): Set<string> {
    const nodes = new Set(chats.keys());
    for (const edge of edges) {
        if (!nodes.delete(edge.id)) continue;
        nodes.add(edge.source).add(edge.target);
    }
    return nodes;
}

/** The agents whose chats go with *nodeIds* and their connections, each once. */
export function chatsGoingWith(nodeIds: readonly string[], edges: readonly Edge[]): string[] {
    const going = new Set(nodeIds);
    const targets = [...nodeIds, ...edges.filter((e) => going.has(e.source) || going.has(e.target)).map((e) => e.id)];
    return [...new Set(targets.flatMap((id) => held.get(id) ?? []))];
}
