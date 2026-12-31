/**
 * Removing a node asks first when it takes away what no Undo brings back:
 * the node someone else is editing ("Ana is editing this node. Remove it
 * anyway?"), and the chats with the agents attached to it or to one of its
 * connections. One question, for all that is removed. Any other removal goes
 * at once. Whoever removes a node someone is editing tells the others
 * (`presence.noteRemoval`), so a tab that was editing it says who did.
 */
import React, { useCallback, useState } from "react";

import ConfirmDialog from "../../components/ConfirmDialog";

/** "Ana", "Ana and Fabio", "Ana, Fabio and Rui". */
export function namesSaid(names: readonly string[]): string {
    const unique = Array.from(new Set(names));
    if (unique.length <= 1) return unique[0] ?? "Someone";
    return `${unique.slice(0, -1).join(", ")} and ${unique[unique.length - 1]}`;
}

/** The question asked before removing *nodeCount* nodes *names* edit. */
export function removalQuestion(names: readonly string[], nodeCount: number): string {
    const people = namesSaid(names);
    const verb = new Set(names).size > 1 ? "are" : "is";
    return nodeCount > 1
        ? `${people} ${verb} editing these nodes. Remove them anyway?`
        : `${people} ${verb} editing this node. Remove it anyway?`;
}

/** What is said of the chats with *agents*, which go with *nodeCount* nodes. */
export function chatsLost(agents: readonly string[], nodeCount: number): string {
    const one = new Set(agents).size === 1;
    return `${one ? "The chat" : "The chats"} with ${namesSaid(agents)} ${one ? "goes" : "go"} with `
        + `${nodeCount > 1 ? "these nodes" : "this node"}, and Undo does not bring ${one ? "it" : "them"} back.`;
}

interface Question {
    title: string;
    body: string;
    confirmLabel: string;
}

function questionOf(editors: readonly string[], editedCount: number, agents: readonly string[], nodeCount: number): Question | null {
    if (editors.length > 0) {
        const asked = removalQuestion(editors, editedCount);
        return {
            title: "Remove while someone is editing?",
            body: agents.length > 0 ? `${chatsLost(agents, nodeCount)}\n\n${asked}` : asked,
            confirmLabel: "Remove",
        };
    }
    if (agents.length === 0) return null;
    return {
        title: new Set(agents).size > 1 ? "Delete the chats too?" : "Delete the chat too?",
        body: chatsLost(agents, nodeCount),
        confirmLabel: "Delete",
    };
}

export function useRemovalAsk(
    editorsOf: (nodeId: string) => string[],
    /** The agents whose chats go with these nodes. */
    chatsOf: (nodeIds: readonly string[]) => string[] = () => [],
): {
    /** Remove *nodeIds* with *proceed*, once asked if that takes away what no
     *  Undo brings back. */
    ask: (nodeIds: readonly string[], proceed: () => void) => void;
    dialog: React.ReactNode;
} {
    const [pending, setPending] = useState<(Question & { proceed: () => void }) | null>(null);

    const ask = useCallback((nodeIds: readonly string[], proceed: () => void) => {
        const edited = nodeIds.filter((id) => editorsOf(id).length > 0);
        const question = questionOf(edited.flatMap((id) => editorsOf(id)), edited.length, chatsOf(nodeIds), nodeIds.length);
        if (question) setPending({ ...question, proceed });
        else proceed();
    }, [editorsOf, chatsOf]);

    const dialog = pending ? (
        <ConfirmDialog
            title={pending.title}
            body={pending.body}
            confirmLabel={pending.confirmLabel}
            cancelLabel="Keep"
            destructive
            onConfirm={() => {
                const { proceed } = pending;
                setPending(null);
                proceed();
            }}
            onCancel={() => setPending(null)}
        />
    ) : null;

    return { ask, dialog };
}
