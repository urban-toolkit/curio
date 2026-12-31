/**
 * Removing a node asks first when it takes away what no Undo brings back
 * (`providers/flow/useRemovalAsk.tsx`): the node someone else is editing, and
 * the chats with the agents attached to it or to one of its connections, which
 * the provider of the agents tells the canvas of
 * (`services/agents/chatsOnCanvas.ts`). Anything else goes at once.
 */
import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { Edge } from "reactflow";

import { useRemovalAsk } from "../../providers/flow/useRemovalAsk";
import type { AgentAttachment } from "../../services/agents";
import {
    chatsByTarget, chatsGoingWith, nodesWithChats, noteChatsOnCanvas, useChatsOnCanvas,
} from "../../services/agents/chatsOnCanvas";

const EDGES = [
    { id: "a-t", source: "a", target: "t" }, { id: "t-u", source: "t", target: "u" },
] as Edge[];

const attached = (attachmentId: string, name: string, targetId: string | undefined, hasMessages = true) => ({
    attachmentId, name, hasMessages, target: { kind: targetId?.includes("-") ? "connection" : "node", targetId },
}) as unknown as AgentAttachment;

/** Who edits each node, by its id. */
let editors: Record<string, string[]> = {};
let ask: ReturnType<typeof useRemovalAsk>["ask"];

const Asks: React.FC = () => {
    const removal = useRemovalAsk((id) => editors[id] ?? [], (ids) => chatsGoingWith(ids, EDGES));
    ask = removal.ask;
    return <>{removal.dialog}</>;
};

/** Ask to remove *ids*: whether they went at once, or what was asked. */
function removing(...ids: string[]) {
    const went = jest.fn();
    act(() => ask(ids, went));
    return went;
}

const said = () => screen.queryByRole("dialog")?.textContent ?? null;

beforeEach(() => {
    editors = {};
    render(<Asks />);
});

afterEach(() => noteChatsOnCanvas());

test("a node nobody edits, whose agents hold no message, goes at once", () => {
    noteChatsOnCanvas(chatsByTarget([attached("1", "Node Builder", "a", false)], {}));
    expect(removing("a")).toHaveBeenCalledTimes(1);
    expect(said()).toBeNull();
});

test("a chat on the node, or on one of its connections, is asked about once, and goes on Delete alone", () => {
    noteChatsOnCanvas(chatsByTarget([attached("1", "Node Builder", "a"), attached("2", "Node Explainer", "t-u")], {}));
    const kept = removing("a");
    expect(said()).toContain("Delete the chat too?");
    expect(said()).toContain("The chat with Node Builder goes with this node, and Undo does not bring it back.");
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect([kept.mock.calls.length, said()]).toEqual([0, null]);

    const both = removing("a", "t");
    expect(said()).toContain("Delete the chats too?");
    expect(said()).toContain(
        "The chats with Node Builder and Node Explainer go with these nodes, and Undo does not bring them back.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect([both.mock.calls.length, said()]).toEqual([1, null]);
});

test("a node someone edits and that has a chat is one question", () => {
    editors = { a: ["Ana"] };
    noteChatsOnCanvas(chatsByTarget([attached("1", "Node Builder", "a")], {}));
    const went = removing("a");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(said()).toContain("The chat with Node Builder goes with this node, and Undo does not bring it back.");
    expect(said()).toContain("Ana is editing this node. Remove it anyway?");
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(went).toHaveBeenCalledTimes(1);
});

test("what this tab holds of a chat counts over what the server listed before it", () => {
    const agents = [attached("1", "Node Builder", "a", false), attached("2", "Node Explainer", "t", true)];
    // A message sent since the listing, and a chat cleared since.
    expect([...chatsByTarget(agents, { 1: [{ role: "user", text: "Hello" }], 2: [] })]).toEqual([["a", ["Node Builder"]]]);
    // The canvas's own agent, and one of an old server, take no node's chat along.
    const unsaid = { ...attached("4", "Node Builder", "u"), hasMessages: undefined };
    expect(chatsByTarget([attached("3", "Dataflow Builder", undefined), unsaid], {}).size).toBe(0);
});

test("the nodes the Delete key asks about are those with a chat, and both ends of a connection with one", () => {
    const chats = chatsByTarget([attached("1", "Node Builder", "a"), attached("2", "Node Explainer", "t-u")], {});
    expect([...nodesWithChats(chats, EDGES)].sort()).toEqual(["a", "t", "u"]);
});

test("a view that reads the chats draws again only when they change", () => {
    let draws = 0;
    const Reads: React.FC = () => {
        draws += 1;
        return <output>{[...useChatsOnCanvas().keys()].join(" ")}</output>;
    };
    const { container } = render(<Reads />);
    act(() => noteChatsOnCanvas(chatsByTarget([attached("1", "Node Builder", "a")], {})));
    expect([container.textContent, draws]).toEqual(["a", 2]);
    act(() => noteChatsOnCanvas(chatsByTarget([attached("1", "Node Builder", "a")], { 1: [{}, {}] })));
    expect(draws).toBe(2);
    act(() => noteChatsOnCanvas());
    expect([container.textContent, draws]).toEqual(["", 3]);
});
