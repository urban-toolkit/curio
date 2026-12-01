/**
 * A tab whose doc Yjs gave a new client id (`providers/collab/docProvider.ts`).
 *
 * Yjs takes another client id for a doc that receives, from someone else, a
 * struct under its own id. The tab's presence keeps the id its awareness was
 * made with, which is the one the server bound to this tab's person: the
 * provider names its presence by that id, never by the doc's new one.
 */
import * as Y from "yjs";
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";
import * as awarenessProtocol from "y-protocols/awareness";

import { DataflowDocProvider } from "../../../providers/collab/docProvider";
import { dataflowToDoc } from "../../../providers/collab/docMapping";

const PROJECT = "3fd026a7-ef31-4fb6-ac24-2d1b099ff7cf";

interface Sent {
    event: string;
    payload: any;
    ack?: (answer: any) => void;
}

class FakeSocket {
    connected = true;
    sent: Sent[] = [];
    private handlers: Record<string, Array<(payload: any) => void>> = {};

    on(event: string, handler: (payload: any) => void) {
        (this.handlers[event] ??= []).push(handler);
    }

    off(event: string, handler: (payload: any) => void) {
        this.handlers[event] = (this.handlers[event] ?? []).filter((h) => h !== handler);
    }

    emit(event: string, payload: any, ack?: (answer: any) => void) {
        this.sent.push({ event, payload, ack });
    }

    /** A message the server sends this socket. */
    receive(message: Uint8Array) {
        for (const handler of this.handlers.yjs ?? []) handler({ projectId: PROJECT, message: message.slice().buffer });
    }

    messages(): Sent[] {
        return this.sent.filter((sent) => sent.event === "yjs");
    }
}

/** What kind of y-protocols frame *sent* carries. */
function kindOf(sent: Sent): string {
    const bytes: Uint8Array = sent.payload.message;
    if (bytes[0] === 1) return "awareness";
    return ["step1", "step2", "update"][bytes[1]];
}

const DATAFLOW = {
    nodes: [{ id: "loader", type: "curio.builtin/code", x: 0, y: 0, content: "x = 1\n" }],
    edges: [],
    name: "Shared",
};

function typeInto(doc: Y.Doc, text: string) {
    const node = doc.getMap("nodes").get("loader") as Y.Map<any>;
    (node.get("content") as Y.Text).insert(0, text);
}

/** The server's doc, which answers a tab's start: step 2, its own step 1, the ack. */
function startOn(server: Y.Doc, socket: FakeSocket, sent: Sent) {
    const decoder = decoding.createDecoder(sent.payload.message);
    decoding.readVarUint(decoder);
    const reply = encoding.createEncoder();
    encoding.writeVarUint(reply, 0);
    syncProtocol.readSyncMessage(decoder, reply, server, "tab");
    socket.receive(encoding.toUint8Array(reply));
    const step1 = encoding.createEncoder();
    encoding.writeVarUint(step1, 0);
    syncProtocol.writeSyncStep1(step1, server);
    socket.receive(encoding.toUint8Array(step1));
    sent.ack?.({ ok: true, docId: "doc-1" });
}

/** Hands *others* the presence *socket* sent from its *from*-th message on. */
function relayPresence(socket: FakeSocket, others: awarenessProtocol.Awareness, from: number) {
    for (const sent of socket.messages().slice(from).filter((m) => kindOf(m) === "awareness")) {
        const decoder = decoding.createDecoder(sent.payload.message);
        decoding.readVarUint(decoder);
        awarenessProtocol.applyAwarenessUpdate(others, decoding.readVarUint8Array(decoder), "server");
    }
}

test("a tab whose doc Yjs gave a new client id keeps its presence under the id it named", () => {
    const socket = new FakeSocket();
    const server = new Y.Doc();
    dataflowToDoc(DATAFLOW, server, "doc-1");
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    startOn(server, socket, socket.messages()[0]);
    const named = provider.awareness.clientID;
    expect(provider.doc.clientID).toBe(named);

    // A struct under the tab's own client id, at its next clock, reaches it:
    // Yjs takes another client id for the tab's doc.
    const forger = new Y.Doc();
    Y.applyUpdate(forger, Y.encodeStateAsUpdate(server));
    forger.clientID = named;
    const before = Y.encodeStateVector(forger);
    typeInto(forger, "# not the tab's\n");
    const relayed = encoding.createEncoder();
    encoding.writeVarUint(relayed, 0);
    syncProtocol.writeUpdate(relayed, Y.encodeStateAsUpdate(forger, before));
    socket.receive(encoding.toUint8Array(relayed));
    expect(provider.doc.clientID).not.toBe(named);

    // Its presence still goes, under the id it named.
    const from = socket.messages().length;
    provider.awareness.setLocalStateField("pointer", { x: 1, y: 2, t: 3 });
    const others = new awarenessProtocol.Awareness(new Y.Doc());
    relayPresence(socket, others, from);
    expect((others.getStates().get(named) as any)?.pointer).toEqual({ x: 1, y: 2, t: 3 });

    // A dropped socket takes everyone else's presence, never the tab's own,
    // and its next start sends that presence again.
    provider.detach();
    expect(provider.awareness.getLocalState()).not.toBeNull();
    const restarted = socket.messages().length;
    provider.attach(socket);
    const step1 = socket.messages().slice(restarted).find((m) => kindOf(m) === "step1")!;
    expect(() => startOn(server, socket, step1)).not.toThrow();
    const again = new awarenessProtocol.Awareness(new Y.Doc());
    relayPresence(socket, again, restarted);
    expect((again.getStates().get(named) as any)?.pointer).toEqual({ x: 1, y: 2, t: 3 });
    others.destroy();
    again.destroy();
    provider.destroy();
});
