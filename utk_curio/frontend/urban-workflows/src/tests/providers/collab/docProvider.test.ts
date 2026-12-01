/**
 * Curio's Yjs provider on the room's socket (`providers/collab/docProvider.ts`),
 * against a server that speaks as `collaboration/dataflow_docs.py` does: the
 * same `yjs` event and y-protocols frames, its answers played here.
 */
import * as Y from "yjs";
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";
import * as awarenessProtocol from "y-protocols/awareness";

import { DataflowDocProvider, KEPT_WAIT_MS, type DocProviderOptions } from "../../../providers/collab/docProvider";
import { dataflowToDoc, docToDataflow } from "../../../providers/collab/docMapping";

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
        // socket.io-client hands a binary attachment over as an ArrayBuffer.
        for (const handler of this.handlers.yjs ?? []) handler({ projectId: PROJECT, message: message.slice().buffer });
    }

    /** Any other event the server sends this socket. */
    deliver(event: string, payload: any) {
        for (const handler of this.handlers[event] ?? []) handler(payload);
    }

    /** What this socket sent of the doc's protocol. */
    messages(): Sent[] {
        return this.sent.filter((sent) => sent.event === "yjs");
    }
}

/** What kind of y-protocols frame *sent* carries: "step1", "step2", "update"
 *  or "awareness". */
function kindOf(sent: Sent): string {
    const bytes: Uint8Array = sent.payload.message;
    if (bytes[0] === 1) return "awareness";
    return ["step1", "step2", "update"][bytes[1]];
}

/** The server's side of a doc, as `dataflow_docs.py` answers a tab. */
class FakeServer {
    doc = new Y.Doc();

    constructor(dataflow: any) {
        dataflowToDoc(dataflow, this.doc, "doc-1");
    }

    /** Answer the tab's step 1: step 2, the server's own step 1, then the ack. */
    start(socket: FakeSocket, sent: Sent, { asEditor = true, ack = { ok: true, docId: "doc-1" } } = {}) {
        this.answer(socket, sent, asEditor);
        sent.ack?.(ack);
    }

    /** What the server sends for the tab's step 1 before its ack: step 2, and
     *  its own step 1 to a tab that edits. */
    answer(socket: FakeSocket, sent: Sent, asEditor = true) {
        const decoder = decoding.createDecoder(sent.payload.message);
        decoding.readVarUint(decoder);
        const reply = encoding.createEncoder();
        encoding.writeVarUint(reply, 0);
        syncProtocol.readSyncMessage(decoder, reply, this.doc, "tab");
        socket.receive(encoding.toUint8Array(reply));
        if (asEditor) {
            const step1 = encoding.createEncoder();
            encoding.writeVarUint(step1, 0);
            syncProtocol.writeSyncStep1(step1, this.doc);
            socket.receive(encoding.toUint8Array(step1));
        }
    }

    /** Apply a tab's step 2 or update, as an owner's or an editor's is. */
    take(sent: Sent, ack: any = { ok: true, kept: {} }) {
        const decoder = decoding.createDecoder(sent.payload.message);
        decoding.readVarUint(decoder);
        syncProtocol.readSyncMessage(decoder, encoding.createEncoder(), this.doc, "tab");
        sent.ack?.(ack);
    }

    /** A tab's step 2 or update at the doc's door (`_at_the_door` in
     *  `dataflow_docs.py`): one that would leave anything waiting in the
     *  server's doc, as a struct past a gap in its client's clocks would, is
     *  refused `invalid_message` and changes nothing; any other is taken.
     *  Whether the door let it in. */
    atTheDoor(sent: Sent): boolean {
        const decoder = decoding.createDecoder(sent.payload.message);
        decoding.readVarUint(decoder);
        decoding.readVarUint(decoder);
        const trial = new Y.Doc();
        Y.applyUpdate(trial, Y.encodeStateAsUpdate(this.doc));
        Y.applyUpdate(trial, decoding.readVarUint8Array(decoder));
        const waits = trial.store.pendingStructs !== null || trial.store.pendingDs !== null;
        trial.destroy();
        if (waits) {
            sent.ack?.({ ok: false, error: "invalid_message" });
            return false;
        }
        this.take(sent);
        return true;
    }

    /** Relay a change someone else made to the server's doc. */
    relay(socket: FakeSocket, change: (doc: Y.Doc) => void) {
        const updates: Uint8Array[] = [];
        const keep = (update: Uint8Array) => updates.push(update);
        this.doc.on("update", keep);
        this.doc.transact(() => change(this.doc));
        this.doc.off("update", keep);
        for (const update of updates) {
            const encoder = encoding.createEncoder();
            encoding.writeVarUint(encoder, 0);
            syncProtocol.writeUpdate(encoder, update);
            socket.receive(encoding.toUint8Array(encoder));
        }
    }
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

test("a tab starts with sync step 1, naming the doc it held", () => {
    const socket = new FakeSocket();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true, docId: "doc-0" });
    provider.attach(socket);

    const [first] = socket.messages();
    expect(kindOf(first)).toBe("step1");
    expect(first.payload.projectId).toBe(PROJECT);
    expect(first.payload.docId).toBe("doc-0");
});

test("it takes the server's doc, answers the server's step 1, and is synced once the start is answered", () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const onSynced = jest.fn();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true, onSynced });
    provider.attach(socket);

    server.start(socket, socket.messages()[0]);

    expect(docToDataflow(provider.doc).nodes[0].content).toBe("x = 1\n");
    expect(socket.messages().map(kindOf)).toContain("step2");
    expect(onSynced).toHaveBeenCalledTimes(1);
    expect(provider.synced).toBe(true);
    expect(provider.docId).toBe("doc-1");
});

test("a change made before the start is answered waits for it, then reaches the server", async () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    // The server's doc comes first: the tab's change lands on it.
    const decoder = decoding.createDecoder(socket.messages()[0].payload.message);
    decoding.readVarUint(decoder);
    const reply = encoding.createEncoder();
    encoding.writeVarUint(reply, 0);
    syncProtocol.readSyncMessage(decoder, reply, server.doc, "tab");
    socket.receive(encoding.toUint8Array(reply));

    typeInto(provider.doc, "# early\n");
    expect(socket.messages().filter((m) => kindOf(m) === "update")).toEqual([]);

    socket.messages()[0].ack?.({ ok: true, docId: "doc-1" });
    const updates = socket.messages().filter((m) => kindOf(m) === "update");
    expect(updates).toHaveLength(1);
    const kept = provider.whenKept(1000);
    expect(provider.isKept()).toBe(false);
    server.take(updates[0]);
    await expect(kept).resolves.toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# early\nx = 1\n");
});

test("each change after the sync goes as it is made, and the server's reach the tab", () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    server.start(socket, socket.messages()[0]);

    typeInto(provider.doc, "# mine\n");
    const updates = socket.messages().filter((m) => kindOf(m) === "update");
    expect(updates).toHaveLength(1);
    server.take(updates[0]);
    server.relay(socket, (doc) => typeInto(doc, "# theirs\n"));

    expect(docToDataflow(provider.doc).nodes[0].content).toBe(docToDataflow(server.doc).nodes[0].content);
    // The server's change came back through no update of the tab's own.
    expect(socket.messages().filter((m) => kindOf(m) === "update")).toHaveLength(1);
});

test("a watcher never sends a change, nor answers the server's step 1", () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const provider = new DataflowDocProvider(PROJECT, { canWrite: false });
    provider.attach(socket);
    server.start(socket, socket.messages()[0], { asEditor: true, ack: { ok: true, docId: "doc-1", role: "watcher" } as any });

    typeInto(provider.doc, "# watched\n");

    expect(socket.messages().map(kindOf).filter((kind) => kind === "update" || kind === "step2")).toEqual([]);
    expect(docToDataflow(provider.doc).nodes[0].content).toBe("# watched\nx = 1\n");
    expect(docToDataflow(server.doc).nodes[0].content).toBe("x = 1\n");
});

test("a doc the server built anew starts the tab again", () => {
    const socket = new FakeSocket();
    const onReload = jest.fn();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true, docId: "doc-0", onReload });
    provider.attach(socket);

    socket.messages()[0].ack?.({ ok: false, error: "reload", docId: "doc-2" });

    expect(onReload).toHaveBeenCalledWith("doc-2");
    expect(provider.synced).toBe(false);
});

test("a change the server refuses as a watcher's turns the tab into a watcher", () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const onReadOnly = jest.fn();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true, onReadOnly });
    provider.attach(socket);
    server.start(socket, socket.messages()[0]);

    typeInto(provider.doc, "# refused\n");
    const [update] = socket.messages().filter((m) => kindOf(m) === "update");
    update.ack?.({ ok: false, error: "read_only" });

    expect(onReadOnly).toHaveBeenCalledTimes(1);
});

/** Hands the others what *socket* sent of its presence from the *from*-th
 *  message on, as the server relays it. */
function relayPresence(socket: FakeSocket, others: awarenessProtocol.Awareness, from = 0) {
    for (const sent of socket.messages().slice(from).filter((m) => kindOf(m) === "awareness")) {
        const decoder = decoding.createDecoder(sent.payload.message);
        decoding.readVarUint(decoder);
        awarenessProtocol.applyAwarenessUpdate(others, decoding.readVarUint8Array(decoder), "server");
    }
}

test("a provider that goes while its socket stays takes its presence, its pointer among it, from the others", () => {
    // A doc started again on the same socket (a reload, a new role) is a new
    // client: the old one's pointer would otherwise stay drawn, frozen.
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    server.start(socket, socket.messages()[0]);
    provider.awareness.setLocalStateField("pointer", { x: 1, y: 2, t: 3 });
    const others = new awarenessProtocol.Awareness(new Y.Doc());
    relayPresence(socket, others);
    const clientId = provider.doc.clientID;
    expect((others.getStates().get(clientId) as any)?.pointer).toEqual({ x: 1, y: 2, t: 3 });

    const before = socket.messages().length;
    provider.destroy();
    relayPresence(socket, others, before);
    expect(others.getStates().has(clientId)).toBe(false);
    others.destroy();
});

test("a provider whose socket went sends nothing as it goes", () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    server.start(socket, socket.messages()[0]);
    socket.connected = false;
    const before = socket.messages().length;
    provider.destroy();
    expect(socket.messages().length).toBe(before);
});

test("this tab's presence goes once synced, everyone else's arrives, and a disconnect clears it", () => {
    const socket = new FakeSocket();
    const server = new FakeServer(DATAFLOW);
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    provider.awareness.setLocalStateField("editing", "loader");
    expect(socket.messages().map(kindOf)).not.toContain("awareness");

    server.start(socket, socket.messages()[0]);
    const sentPresence = socket.messages().filter((m) => kindOf(m) === "awareness");
    expect(sentPresence.length).toBeGreaterThan(0);

    const other = new awarenessProtocol.Awareness(new Y.Doc());
    other.setLocalState({ editing: "loader", user: { name: "Ana" } });
    const encoder = encoding.createEncoder();
    encoding.writeVarUint(encoder, 1);
    encoding.writeVarUint8Array(encoder, awarenessProtocol.encodeAwarenessUpdate(other, [other.clientID]));
    socket.receive(encoding.toUint8Array(encoder));
    expect((provider.awareness.getStates().get(other.clientID) as any)?.user?.name).toBe("Ana");

    provider.detach();
    expect(provider.awareness.getStates().has(other.clientID)).toBe(false);
    other.destroy();
    provider.destroy();
});

/** The message that answers a tab's queued updates once their batch is applied. */
const KEPT = "yjs_kept";

/** A tab synced with *server*, its answer to the server's step 1 answered too,
 *  so it holds nothing in flight. */
function syncedTab(
    server: FakeServer,
    options: Partial<DocProviderOptions> = {},
): { socket: FakeSocket; provider: DataflowDocProvider } {
    const socket = new FakeSocket();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true, ...options });
    provider.attach(socket);
    server.start(socket, socket.messages()[0]);
    for (const step2 of socket.messages().filter((m) => kindOf(m) === "step2")) server.take(step2);
    expect(provider.isKept()).toBe(true);
    return { socket, provider };
}

test("an update the server queued stays in flight until its kept message answers it", async () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "# queued\n");
    const [update] = socket.messages().filter((m) => kindOf(m) === "update");
    const kept = provider.whenKept(1000);
    server.take(update, { ok: true, queued: true });
    expect(provider.isKept()).toBe(false);

    socket.deliver(KEPT, { projectId: "another-dataflow", answered: 1, kept: {} });
    expect(provider.isKept()).toBe(false);
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: { [String(provider.doc.clientID)]: 9 } });
    expect(provider.isKept()).toBe(true);
    await expect(kept).resolves.toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# queued\nx = 1\n");
});

test("one kept message answers each update it names, even before their queued acks come", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "a");
    typeInto(provider.doc, "b");
    typeInto(provider.doc, "c");
    const updates = socket.messages().filter((m) => kindOf(m) === "update");
    expect(updates).toHaveLength(3);
    server.take(updates[0], { ok: true, queued: true });

    socket.deliver(KEPT, { projectId: PROJECT, answered: 2, kept: {} });
    expect(provider.isKept()).toBe(false);
    server.take(updates[1], { ok: true, queued: true });
    server.take(updates[2], { ok: true, queued: true });
    expect(provider.isKept()).toBe(false);
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {} });
    expect(provider.isKept()).toBe(true);
});

test("a kept message saying the server lost this tab's sync starts the sync again", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "# lost\n");
    const [update] = socket.messages().filter((m) => kindOf(m) === "update");
    server.take(update, { ok: true, queued: true });
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { not_synced: 1 } });

    const starts = socket.messages().filter((m) => kindOf(m) === "step1");
    expect(starts).toHaveLength(2);
    // The change is the server's only once the new sync has carried it.
    expect(provider.isKept()).toBe(false);
    server.start(socket, starts[1]);
    for (const step2 of socket.messages().filter((m) => kindOf(m) === "step2").slice(1)) server.take(step2);
    expect(provider.isKept()).toBe(true);
});

test("a change the socket dropped unanswered is not kept until the next sync has carried it", async () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "# dropped\n");
    expect(socket.messages().filter((m) => kindOf(m) === "update")).toHaveLength(1);
    // The socket drops before the server answers: the change may never have
    // reached it, so closing the tab must still ask.
    socket.connected = false;
    provider.detach();
    expect(provider.isKept()).toBe(false);

    // The room joins the tab again on a new socket, whose sync carries what
    // the server lacks of this tab's changes.
    const again = new FakeSocket();
    provider.attach(again);
    const kept = provider.whenKept(1000);
    expect(provider.isKept()).toBe(false);
    server.start(again, again.messages()[0]);
    const carried = again.messages().filter((m) => kindOf(m) === "step2");
    expect(carried).toHaveLength(1);
    expect(provider.isKept()).toBe(false);
    server.take(carried[0]);

    await expect(kept).resolves.toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# dropped\nx = 1\n");
});

test("a change the server took before the socket dropped is kept once the next sync is answered", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "# taken\n");
    const [update] = socket.messages().filter((m) => kindOf(m) === "update");
    // The server applies it, but its answer is lost with the socket.
    const decoder = decoding.createDecoder(update.payload.message);
    decoding.readVarUint(decoder);
    syncProtocol.readSyncMessage(decoder, encoding.createEncoder(), server.doc, "tab");
    socket.connected = false;
    provider.detach();
    expect(provider.isKept()).toBe(false);

    const again = new FakeSocket();
    provider.attach(again);
    server.start(again, again.messages()[0]);
    expect(provider.isKept()).toBe(false);
    for (const step2 of again.messages().filter((m) => kindOf(m) === "step2")) server.take(step2);

    // Nothing was missing: the change is kept, and the server holds it once.
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# taken\nx = 1\n");
});

/** What *socket* sent of the doc's protocol of one *kind* (`kindOf`). */
function sentOf(socket: FakeSocket, kind: string): Sent[] {
    return socket.messages().filter((m) => kindOf(m) === kind);
}

/*
 * A change the server's door refuses (`invalid_message`, `_at_the_door` in
 * `dataflow_docs.py`) is not the server's, and the tab's doc no longer matches
 * the server's, so its next changes would be refused too. One new sync carries
 * what the server lacks; a refusal of what that sync carried is the end.
 */

test("a change the server refuses is not kept, and one new sync carries what the server lacks", async () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "# refused\n");
    const [update] = sentOf(socket, "update");
    const kept = provider.whenKept(1000);
    update.ack?.({ ok: false, error: "invalid_message" });

    expect(provider.isKept()).toBe(false);
    const starts = sentOf(socket, "step1");
    expect(starts).toHaveLength(2);
    server.start(socket, starts[1]);
    // The tab's answer to the server's step 1 carries the change again.
    const carried = sentOf(socket, "step2").slice(1);
    expect(carried).toHaveLength(1);
    expect(provider.isKept()).toBe(false);
    server.take(carried[0]);

    await expect(kept).resolves.toBe(true);
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# refused\nx = 1\n");
    // The tab's changes go as they are made again.
    typeInto(provider.doc, "# next\n");
    expect(sentOf(socket, "update")).toHaveLength(2);
});

test("a kept message that refuses one of this tab's queued updates does the same", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "# queued\n");
    const [update] = sentOf(socket, "update");
    update.ack?.({ ok: true, queued: true });
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { invalid_message: 1 } });

    expect(provider.isKept()).toBe(false);
    const starts = sentOf(socket, "step1");
    expect(starts).toHaveLength(2);
    server.start(socket, starts[1]);
    for (const step2 of sentOf(socket, "step2").slice(1)) server.take(step2);
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# queued\nx = 1\n");
});

test("the updates sent before it start no other sync: it waits for their answers, and changes made meanwhile go after it", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "a");
    typeInto(provider.doc, "b");
    typeInto(provider.doc, "c");
    const [first, second, third] = sentOf(socket, "update");
    first.ack?.({ ok: false, error: "invalid_message" });
    // The two sent after it do not land either, and their answers are still
    // to come: what the tab changes now waits in it.
    typeInto(provider.doc, "d");
    expect(sentOf(socket, "update")).toHaveLength(3);
    expect(sentOf(socket, "step1")).toHaveLength(1);
    second.ack?.({ ok: false, error: "invalid_message" });
    third.ack?.({ ok: true, queued: true });
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { invalid_message: 1 } });

    // Every answer is in: one new sync, and none of those refusals ended it.
    const starts = sentOf(socket, "step1");
    expect(starts).toHaveLength(2);
    expect(onRefused).not.toHaveBeenCalled();
    server.start(socket, starts[1]);
    for (const step2 of sentOf(socket, "step2").slice(1)) server.take(step2);
    const waited = sentOf(socket, "update").slice(3);
    expect(waited).toHaveLength(1);
    server.take(waited[0]);

    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("dcbax = 1\n");
    expect(sentOf(socket, "step1")).toHaveLength(2);
    expect(onRefused).not.toHaveBeenCalled();
});

test("a socket that drops before the new sync starts it on the next socket, once", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    typeInto(provider.doc, "a");
    typeInto(provider.doc, "b");
    sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
    typeInto(provider.doc, "c");
    expect(sentOf(socket, "update")).toHaveLength(2);
    // The second's answer never comes: its socket drops.
    socket.connected = false;
    provider.detach();

    const again = new FakeSocket();
    provider.attach(again);
    const starts = sentOf(again, "step1");
    expect(starts).toHaveLength(1);
    server.start(again, starts[0]);
    for (const step2 of sentOf(again, "step2")) server.take(step2);
    for (const update of sentOf(again, "update")) server.take(update);

    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("cbax = 1\n");
    expect(sentOf(again, "step1")).toHaveLength(1);
});

test("a refusal of what the new sync carried ends it: the tab says so once, sends none of its changes, and starts no sync again", async () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "# needs what the server lost\n");
    sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
    const starts = sentOf(socket, "step1");
    expect(starts).toHaveLength(2);
    server.start(socket, starts[1]);
    const carried = sentOf(socket, "step2").slice(1);
    expect(carried).toHaveLength(1);
    carried[0].ack?.({ ok: false, error: "invalid_message" });

    expect(onRefused).toHaveBeenCalledTimes(1);
    expect(provider.refused).toBe(true);
    expect(provider.isKept()).toBe(false);
    await expect(provider.whenKept(1000)).resolves.toBe(false);

    // What it changes from now on stays in the tab, and a refusal starts
    // nothing: two syncs in all.
    typeInto(provider.doc, "# more\n");
    expect(sentOf(socket, "update")).toHaveLength(1);
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { invalid_message: 1 } });
    expect(sentOf(socket, "step1")).toHaveLength(2);

    // A socket that drops and comes back takes the server's doc again and
    // still sends none of the tab's: the tab stays not kept.
    socket.connected = false;
    provider.detach();
    const again = new FakeSocket();
    provider.attach(again);
    server.start(again, sentOf(again, "step1")[0]);
    expect(sentOf(again, "step2")).toEqual([]);
    expect(sentOf(again, "update")).toEqual([]);
    expect(provider.isKept()).toBe(false);
    expect(onRefused).toHaveBeenCalledTimes(1);
});

/*
 * A start the server has not answered yet, a reconnect's or any other: what
 * the tab changes meanwhile waits for its answer, as the changes it held
 * offline do. Sent sooner, it would reach the server ahead of the changes the
 * start's sync carries, which it builds on, and the doc's door would refuse it.
 */

/** The server reading what *socket* sent from its *from*-th message on, in the
 *  order sent, until the tab sends nothing more: each start answered as
 *  `_start` answers it, each step 2 or update at the doc's door. The kinds of
 *  the frames the door refused. */
function serve(server: FakeServer, socket: FakeSocket, from: number): string[] {
    const refused: string[] = [];
    for (let next = from; next < socket.messages().length; next++) {
        const sent = socket.messages()[next];
        const kind = kindOf(sent);
        if (kind === "step1") server.start(socket, sent);
        else if (kind !== "awareness" && !server.atTheDoor(sent)) refused.push(kind);
    }
    return refused;
}

/** A synced tab whose socket dropped and came back while it held a change
 *  made offline: the room joined it again, and its start is on its way,
 *  unanswered. *from* is where its messages since the drop begin. */
function reconnectedWithAnOfflineChange(server: FakeServer, options: Partial<DocProviderOptions> = {}) {
    const { socket, provider } = syncedTab(server, options);
    socket.connected = false;
    provider.detach();
    typeInto(provider.doc, "# offline\n");
    socket.connected = true;
    const from = socket.messages().length;
    provider.attach(socket);
    return { socket, provider, from };
}

test("a change made while a reconnect's start is unanswered waits for its answer, then goes with the changes held offline", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider, from } = reconnectedWithAnOfflineChange(server);

    typeInto(provider.doc, "# at once\n");
    // Nothing but the start went: the change waits in the tab.
    expect(socket.messages().slice(from).map(kindOf)).toEqual(["step1"]);

    // Once the start is answered, one update carries what the tab held, the
    // change made meanwhile with the offline one: alone, it brings the
    // server both.
    server.start(socket, socket.messages()[from]);
    const updates = sentOf(socket, "update");
    expect(updates).toHaveLength(1);
    expect(server.atTheDoor(updates[0])).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# at once\n# offline\nx = 1\n");
});

test("the doc's door refuses nothing that tab sends, no sync starts again, and its next change goes at once", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider, from } = reconnectedWithAnOfflineChange(server, { onRefused });

    typeInto(provider.doc, "# at once\n");
    // The server reads what the tab sends in the order sent, as
    // `dataflow_docs.py` does.
    expect(serve(server, socket, from)).toEqual([]);
    expect(sentOf(socket, "step1")).toHaveLength(2);
    expect(onRefused).not.toHaveBeenCalled();
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# at once\n# offline\nx = 1\n");

    // The start is answered: a change goes as it is made, as before the drop.
    const answered = socket.messages().length;
    typeInto(provider.doc, "# after\n");
    expect(socket.messages().slice(answered).map(kindOf)).toEqual(["update"]);
    expect(serve(server, socket, answered)).toEqual([]);
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# after\n# at once\n# offline\nx = 1\n");
});

test("a change made while a lost sync's new start is unanswered waits for its answer too", () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);

    // The server queues a change, then loses this tab's sync (a backend that
    // restarted) before it applies it: the new sync carries it.
    typeInto(provider.doc, "# lost\n");
    sentOf(socket, "update")[0].ack?.({ ok: true, queued: true });
    const from = socket.messages().length;
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { not_synced: 1 } });
    typeInto(provider.doc, "# at once\n");
    expect(socket.messages().slice(from).map(kindOf)).toEqual(["step1"]);

    expect(serve(server, socket, from)).toEqual([]);
    expect(sentOf(socket, "step1")).toHaveLength(2);
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# at once\n# lost\nx = 1\n");
});

test("a change made after a start the server could not answer waits for the start it asks again", () => {
    jest.useFakeTimers();
    try {
        const server = new FakeServer(DATAFLOW);
        const { socket, provider, from } = reconnectedWithAnOfflineChange(server);

        // The server cannot open the doc now: the tab asks again in a moment.
        socket.messages()[from].ack?.({ ok: false, error: "unavailable" });
        typeInto(provider.doc, "# meanwhile\n");
        expect(socket.messages().slice(from).map(kindOf)).toEqual(["step1"]);

        jest.runOnlyPendingTimers();
        expect(serve(server, socket, from + 1)).toEqual([]);
        expect(sentOf(socket, "step1")).toHaveLength(3);
        expect(provider.isKept()).toBe(true);
        expect(docToDataflow(server.doc).nodes[0].content).toBe("# meanwhile\n# offline\nx = 1\n");
    } finally {
        jest.useRealTimers();
    }
});

test("a first load's change, made before its start is answered, still goes after it, and the door takes it", () => {
    const server = new FakeServer(DATAFLOW);
    const socket = new FakeSocket();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: true });
    provider.attach(socket);
    // The server's answers come before its ack, as `_start` sends them, and
    // the tab changes the doc they brought meanwhile.
    server.answer(socket, socket.messages()[0]);
    typeInto(provider.doc, "# early\n");
    expect(sentOf(socket, "update")).toEqual([]);

    socket.messages()[0].ack?.({ ok: true, docId: "doc-1" });
    expect(serve(server, socket, 1)).toEqual([]);
    expect(provider.isKept()).toBe(true);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("# early\nx = 1\n");
});

/*
 * Every answer that says the server did not keep a change is not kept. A
 * hosted guest's copy that could not be made for it (`unavailable`) leaves it
 * out of the server's doc, and so does a batch that failed before its log
 * held it, whose changes the server takes back out of its doc
 * (`not_applied`): each takes the one new sync a change the door refused
 * takes, which may keep it. A change the server's doc may hold with no log of
 * it (`not_kept`) is one a new sync would carry nothing of and read as kept; a
 * socket the room no longer has (`not_joined`), or one with no sign-in
 * (`unauthorized`), keeps no change of the tab's, whatever sync it starts. For
 * those the tab says so at once, with the same words.
 */

describe.each([["unavailable"], ["not_applied"]])("a change answered %s", (error) => {
    test("is not kept, and one new sync carries what the server lacks", async () => {
        const server = new FakeServer(DATAFLOW);
        const onRefused = jest.fn();
        const { socket, provider } = syncedTab(server, { onRefused });

        typeInto(provider.doc, "# lost\n");
        const [update] = sentOf(socket, "update");
        const kept = provider.whenKept(1000);
        update.ack?.({ ok: false, error });

        expect(provider.isKept()).toBe(false);
        const starts = sentOf(socket, "step1");
        expect(starts).toHaveLength(2);
        server.start(socket, starts[1]);
        const carried = sentOf(socket, "step2").slice(1);
        expect(carried).toHaveLength(1);
        expect(provider.isKept()).toBe(false);
        server.take(carried[0]);

        await expect(kept).resolves.toBe(true);
        expect(docToDataflow(server.doc).nodes[0].content).toBe("# lost\nx = 1\n");
        expect(onRefused).not.toHaveBeenCalled();
    });

    test("in a kept message, is not kept either, and the new sync carries it", () => {
        const server = new FakeServer(DATAFLOW);
        const { socket, provider } = syncedTab(server);

        typeInto(provider.doc, "# queued\n");
        sentOf(socket, "update")[0].ack?.({ ok: true, queued: true });
        socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { [error]: 1 } });

        expect(provider.isKept()).toBe(false);
        const starts = sentOf(socket, "step1");
        expect(starts).toHaveLength(2);
        server.start(socket, starts[1]);
        for (const step2 of sentOf(socket, "step2").slice(1)) server.take(step2);
        expect(provider.isKept()).toBe(true);
        expect(docToDataflow(server.doc).nodes[0].content).toBe("# queued\nx = 1\n");
    });

    test("again for what the new sync carried, ends it: the tab says so once and keeps nothing more", async () => {
        const server = new FakeServer(DATAFLOW);
        const onRefused = jest.fn();
        const { socket, provider } = syncedTab(server, { onRefused });

        typeInto(provider.doc, "# lost twice\n");
        sentOf(socket, "update")[0].ack?.({ ok: false, error });
        const starts = sentOf(socket, "step1");
        expect(starts).toHaveLength(2);
        server.start(socket, starts[1]);
        const carried = sentOf(socket, "step2").slice(1);
        expect(carried).toHaveLength(1);
        carried[0].ack?.({ ok: false, error });

        expect(onRefused).toHaveBeenCalledTimes(1);
        expect(provider.refused).toBe(true);
        expect(provider.isKept()).toBe(false);
        await expect(provider.whenKept(1000)).resolves.toBe(false);
        typeInto(provider.doc, "# more\n");
        expect(sentOf(socket, "update")).toHaveLength(1);
        expect(sentOf(socket, "step1")).toHaveLength(2);
    });
});

describe.each([["not_kept"], ["not_joined"], ["unauthorized"]])("a change answered %s", (error) => {
    test("is not kept, and the tab says so at once: no sync on that socket keeps it or can tell it kept", async () => {
        const server = new FakeServer(DATAFLOW);
        const onRefused = jest.fn();
        const { socket, provider } = syncedTab(server, { onRefused });

        typeInto(provider.doc, "# nowhere\n");
        const [update] = sentOf(socket, "update");
        const kept = provider.whenKept(1000);
        update.ack?.({ ok: false, error });

        expect(onRefused).toHaveBeenCalledTimes(1);
        expect(provider.refused).toBe(true);
        expect(provider.isKept()).toBe(false);
        await expect(kept).resolves.toBe(false);
        // No sync starts again on that socket, and the tab sends none of its changes.
        expect(sentOf(socket, "step1")).toHaveLength(1);
        typeInto(provider.doc, "# more\n");
        expect(sentOf(socket, "update")).toHaveLength(1);
    });

    test("in a kept message, is not kept either, and the tab says so at once", async () => {
        const server = new FakeServer(DATAFLOW);
        const onRefused = jest.fn();
        const { socket, provider } = syncedTab(server, { onRefused });

        typeInto(provider.doc, "# queued\n");
        sentOf(socket, "update")[0].ack?.({ ok: true, queued: true });
        socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { [error]: 1 } });

        expect(onRefused).toHaveBeenCalledTimes(1);
        expect(provider.isKept()).toBe(false);
        await expect(provider.whenKept(1000)).resolves.toBe(false);
        expect(sentOf(socket, "step1")).toHaveLength(1);
    });
});

test("a change the server applied but could not log is not kept, though a new sync would find nothing to carry", async () => {
    // The batch applied the change to the server's doc, then its log write
    // failed: the server's doc holds it, its log does not, and the answer is
    // `not_kept`. A new sync's answer to the server's step 1 would carry
    // nothing, the server would answer ok, and the tab would read Saved.
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "# applied, not logged\n");
    const [update] = sentOf(socket, "update");
    server.take(update, { ok: false, error: "not_kept" });

    expect(docToDataflow(server.doc).nodes[0].content).toBe("# applied, not logged\nx = 1\n");
    expect(onRefused).toHaveBeenCalledTimes(1);
    expect(provider.refused).toBe(true);
    expect(provider.isKept()).toBe(false);
    await expect(provider.whenKept(1000)).resolves.toBe(false);
    expect(sentOf(socket, "step1")).toHaveLength(1);
});

test("a kept message that refuses one update for a new sync and another for good ends it at once", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "a");
    typeInto(provider.doc, "b");
    for (const update of sentOf(socket, "update")) update.ack?.({ ok: true, queued: true });
    socket.deliver(KEPT, { projectId: PROJECT, answered: 2, kept: {}, refused: { invalid_message: 1, not_kept: 1 } });

    expect(onRefused).toHaveBeenCalledTimes(1);
    expect(provider.refused).toBe(true);
    expect(sentOf(socket, "step1")).toHaveLength(1);
});

test("a watcher's provider started on the socket of a writer's that went hears none of the writer's refusals", () => {
    // The tab's role became a watcher's: its doc starts again on the same
    // socket, while the server still answers what the writer's sent.
    const server = new FakeServer(DATAFLOW);
    const { socket, provider } = syncedTab(server);
    typeInto(provider.doc, "# the writer's\n");
    typeInto(provider.doc, "# and more\n");
    for (const update of sentOf(socket, "update")) update.ack?.({ ok: true, queued: true });
    provider.destroy();

    const onRefused = jest.fn();
    const onReadOnly = jest.fn();
    const watcher = new DataflowDocProvider(PROJECT, { canWrite: false, onRefused, onReadOnly });
    const from = socket.messages().length;
    watcher.attach(socket);
    server.start(socket, socket.messages()[from], { asEditor: false });
    expect(watcher.isKept()).toBe(true);

    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { invalid_message: 1 } });
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { not_kept: 1 } });
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { not_synced: 1 } });

    // The writer's start and the watcher's, and no other.
    expect(sentOf(socket, "step1")).toHaveLength(2);
    expect(onRefused).not.toHaveBeenCalled();
    expect(onReadOnly).not.toHaveBeenCalled();
    expect(watcher.refused).toBe(false);
    expect(watcher.isKept()).toBe(true);
});

/*
 * The tab's role changed twice while a writer's updates were queued: the
 * writer's provider went, a watcher's took its socket, and another writer's
 * took the socket from the watcher's. The server still answers what the first
 * writer's sent, and a kept message names how many updates it answers, not
 * whose: each provider counts kept only its own, and acts on no refusal of
 * another's, whichever provider hears it.
 */

/** A writer's provider on a socket of *server*'s, its updates sent, then a
 *  watcher's provider in its place, synced, then *listening* while the
 *  watcher's listens, then another writer's in the watcher's place, synced. */
function writerAfterAWatcher(
    server: FakeServer,
    firstWrites: (doc: Y.Doc) => void,
    listening: (socket: FakeSocket) => void = () => {},
    options: Partial<DocProviderOptions> = {},
): { socket: FakeSocket; second: DataflowDocProvider } {
    const { socket, provider: first } = syncedTab(server);
    firstWrites(first.doc);
    for (const update of sentOf(socket, "update")) update.ack?.({ ok: true, queued: true });
    first.destroy();

    const watcher = new DataflowDocProvider(PROJECT, { canWrite: false });
    let from = socket.messages().length;
    watcher.attach(socket);
    server.start(socket, socket.messages()[from], { asEditor: false });
    listening(socket);
    watcher.destroy();

    const second = new DataflowDocProvider(PROJECT, { canWrite: true, ...options });
    from = socket.messages().length;
    second.attach(socket);
    server.start(socket, socket.messages()[from]);
    for (const step2 of socket.messages().slice(from).filter((m) => kindOf(m) === "step2")) server.take(step2);
    expect(second.isKept()).toBe(true);
    return { socket, second };
}

test("a writer's provider that took the socket of a writer's that went counts none of that one's updates kept", async () => {
    const server = new FakeServer(DATAFLOW);
    const { socket, second } = writerAfterAWatcher(server, (doc) => typeInto(doc, "# the first writer's\n"));

    typeInto(second.doc, "# the second's\n");
    const mine = sentOf(socket, "update").slice(1);
    expect(mine).toHaveLength(1);
    mine[0].ack?.({ ok: true, queued: true });
    const kept = second.whenKept(1000);

    // The server answers the first writer's update, then the second's.
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {} });
    expect(second.isKept()).toBe(false);
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: { [String(second.doc.clientID)]: 9 } });
    expect(second.isKept()).toBe(true);
    await expect(kept).resolves.toBe(true);
});

test("nor acts on that one's refusals, heard while the watcher's listened or after", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const onReadOnly = jest.fn();
    const { socket, second } = writerAfterAWatcher(
        server,
        (doc) => {
            typeInto(doc, "a");
            typeInto(doc, "b");
        },
        // The first writer's first update is refused while the watcher's listens.
        (watching) => watching.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { not_kept: 1 } }),
        { onRefused, onReadOnly },
    );

    typeInto(second.doc, "c");
    const mine = sentOf(socket, "update").slice(2);
    expect(mine).toHaveLength(1);
    mine[0].ack?.({ ok: true, queued: true });
    // The first writer's second update is refused while the second listens.
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {}, refused: { not_kept: 1 } });

    expect(onRefused).not.toHaveBeenCalled();
    expect(onReadOnly).not.toHaveBeenCalled();
    expect(second.refused).toBe(false);
    expect(second.isKept()).toBe(false);
    // The first writer's start, the watcher's and the second's, and no other.
    expect(sentOf(socket, "step1")).toHaveLength(3);
    socket.deliver(KEPT, { projectId: PROJECT, answered: 1, kept: {} });
    expect(second.isKept()).toBe(true);
    expect(onRefused).not.toHaveBeenCalled();
});

/*
 * A start answered with another doc than the tab's (`reload`): the server
 * built its doc anew, so what the tab holds that the server does not can land
 * on it no more. A tab that holds such a change says so, as at the final
 * refusal, and starts again on no doc; one that holds none starts again on
 * the server's, as before.
 */

test("a new sync answered with another doc says the change it was to carry cannot be kept, and starts no doc again", async () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const onReload = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused, onReload });

    typeInto(provider.doc, "# refused\n");
    sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
    const starts = sentOf(socket, "step1");
    expect(starts).toHaveLength(2);
    starts[1].ack?.({ ok: false, error: "reload", docId: "doc-2" });

    expect(onReload).not.toHaveBeenCalled();
    expect(onRefused).toHaveBeenCalledTimes(1);
    expect(provider.refused).toBe(true);
    expect(provider.isKept()).toBe(false);
    await expect(provider.whenKept(1000)).resolves.toBe(false);
});

test("so does a reconnect's start answered with another doc while the tab holds a change made offline", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const onReload = jest.fn();
    const { socket, provider, from } = reconnectedWithAnOfflineChange(server, { onRefused, onReload });

    socket.messages()[from].ack?.({ ok: false, error: "reload", docId: "doc-2" });

    expect(onReload).not.toHaveBeenCalled();
    expect(onRefused).toHaveBeenCalledTimes(1);
    expect(provider.refused).toBe(true);
});

test("a reconnect's start answered with another doc while the tab holds nothing unkept starts it again on the server's", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const onReload = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused, onReload });
    socket.connected = false;
    provider.detach();
    socket.connected = true;
    const from = socket.messages().length;
    provider.attach(socket);

    socket.messages()[from].ack?.({ ok: false, error: "reload", docId: "doc-2" });

    expect(onReload).toHaveBeenCalledWith("doc-2");
    expect(onRefused).not.toHaveBeenCalled();
});

/*
 * The server built its doc anew while this tab held the doc it replaced: it
 * tells the tab so at once (`yjs_reload`, `reloadEvent` in
 * `src/contracts/dataflowDoc.json`), and relays it nothing of the new doc. The
 * tab does what a start answered `reload` does: a tab that holds a change the
 * server lacks says so, and one that holds none, a watcher's among them,
 * starts again on the server's doc.
 */

/** The server's word that it built its doc anew. */
const RELOAD = "yjs_reload";

test("a tab told its doc was built anew starts again on the server's at once", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const onReload = jest.fn();
    const { socket } = syncedTab(server, { onRefused, onReload });

    // Another dataflow's word, and a word of the doc the tab holds, are not its.
    socket.deliver(RELOAD, { projectId: "another-dataflow", docId: "doc-2" });
    socket.deliver(RELOAD, { projectId: PROJECT, docId: "doc-1" });
    expect(onReload).not.toHaveBeenCalled();
    socket.deliver(RELOAD, { projectId: PROJECT, docId: "doc-2" });

    expect(onReload).toHaveBeenCalledTimes(1);
    expect(onReload).toHaveBeenCalledWith("doc-2");
    expect(onRefused).not.toHaveBeenCalled();
});

test("a tab told its doc was built anew while it holds a change the server lacks says it cannot be kept", async () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const onReload = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused, onReload });
    typeInto(provider.doc, "# unanswered\n");
    expect(sentOf(socket, "update")).toHaveLength(1);

    socket.deliver(RELOAD, { projectId: PROJECT, docId: "doc-2" });

    expect(onReload).not.toHaveBeenCalled();
    expect(onRefused).toHaveBeenCalledTimes(1);
    expect(provider.refused).toBe(true);
    await expect(provider.whenKept(1000)).resolves.toBe(false);
});

test("a watcher's tab told its doc was built anew starts again on the server's too", () => {
    const server = new FakeServer(DATAFLOW);
    const onReload = jest.fn();
    const socket = new FakeSocket();
    const provider = new DataflowDocProvider(PROJECT, { canWrite: false, onReload });
    provider.attach(socket);
    server.start(socket, socket.messages()[0], { asEditor: false });
    expect(provider.synced).toBe(true);

    socket.deliver(RELOAD, { projectId: PROJECT, docId: "doc-2" });

    expect(onReload).toHaveBeenCalledWith("doc-2");
    provider.destroy();
});

/*
 * A start the server refuses for a reason no later start on the same socket
 * changes: the room no longer has the socket (`not_joined`), it has no
 * sign-in (`unauthorized`), another process keeps the dataflow
 * (`not_the_owner`), the dataflow is gone (`unknown_project`,
 * `no_dataflow`), its doc cannot be built (`unmappable`), or the start does
 * not read (`invalid_message`, `invalid_payload`, `invalid_project_id`).
 * Asked again each second, it read Saving... for good, with no toast. A tab
 * whose changes the doc keeps says so, as at the final refusal, and asks no
 * more; one bound to no doc yet, or a watcher's, asks no more and says
 * nothing. Only a doc the server cannot open now (`unavailable`) is asked
 * for again.
 */

const STARTS_NO_LATER_ONE_CHANGES = [
    "not_joined", "unauthorized", "not_the_owner", "unknown_project", "no_dataflow", "unmappable",
    "invalid_message", "invalid_payload", "invalid_project_id",
];
/** Longer than any wait the provider asks again after. */
const LONG_AFTER_MS = 60 * 1000;

describe.each(STARTS_NO_LATER_ONE_CHANGES.map((error) => [error]))("a start answered %s", (error) => {
    test("as the new sync for a refused change, ends it: the tab says so once and asks no more", async () => {
        jest.useFakeTimers();
        try {
            const server = new FakeServer(DATAFLOW);
            const onRefused = jest.fn();
            const { socket, provider } = syncedTab(server, { onRefused });

            typeInto(provider.doc, "# refused\n");
            sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
            const starts = sentOf(socket, "step1");
            expect(starts).toHaveLength(2);
            starts[1].ack?.({ ok: false, error });

            expect(onRefused).toHaveBeenCalledTimes(1);
            expect(provider.refused).toBe(true);
            expect(provider.isKept()).toBe(false);
            await expect(provider.whenKept(1000)).resolves.toBe(false);
            jest.advanceTimersByTime(LONG_AFTER_MS);
            expect(sentOf(socket, "step1")).toHaveLength(2);
            expect(onRefused).toHaveBeenCalledTimes(1);
        } finally {
            jest.useRealTimers();
        }
    });

    test("as the new sync for a lost one, ends it too", () => {
        jest.useFakeTimers();
        try {
            const server = new FakeServer(DATAFLOW);
            const onRefused = jest.fn();
            const { socket, provider } = syncedTab(server, { onRefused });

            typeInto(provider.doc, "# lost\n");
            sentOf(socket, "update")[0].ack?.({ ok: false, error: "not_synced" });
            const starts = sentOf(socket, "step1");
            expect(starts).toHaveLength(2);
            starts[1].ack?.({ ok: false, error });

            expect(onRefused).toHaveBeenCalledTimes(1);
            expect(provider.refused).toBe(true);
            jest.advanceTimersByTime(LONG_AFTER_MS);
            expect(sentOf(socket, "step1")).toHaveLength(2);
        } finally {
            jest.useRealTimers();
        }
    });

    test("bound to no doc yet, or a watcher's, asks no more and says nothing", () => {
        jest.useFakeTimers();
        try {
            for (const canWrite of [true, false]) {
                const socket = new FakeSocket();
                const onRefused = jest.fn();
                const provider = new DataflowDocProvider(PROJECT, { canWrite, onRefused });
                provider.attach(socket);
                socket.messages()[0].ack?.({ ok: false, error });

                jest.advanceTimersByTime(LONG_AFTER_MS);
                expect(sentOf(socket, "step1")).toHaveLength(1);
                expect(onRefused).not.toHaveBeenCalled();
                expect(provider.refused).toBe(false);
                provider.destroy();
            }
        } finally {
            jest.useRealTimers();
        }
    });
});

test("a new sync's start the server cannot open the doc for now is asked again, and keeps the change", () => {
    jest.useFakeTimers();
    try {
        const server = new FakeServer(DATAFLOW);
        const onRefused = jest.fn();
        const { socket, provider } = syncedTab(server, { onRefused });

        typeInto(provider.doc, "# refused\n");
        sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
        sentOf(socket, "step1")[1].ack?.({ ok: false, error: "unavailable" });
        expect(sentOf(socket, "step1")).toHaveLength(2);

        jest.advanceTimersByTime(LONG_AFTER_MS);
        const starts = sentOf(socket, "step1");
        expect(starts).toHaveLength(3);
        server.start(socket, starts[2]);
        for (const step2 of sentOf(socket, "step2").slice(1)) server.take(step2);

        expect(provider.isKept()).toBe(true);
        expect(onRefused).not.toHaveBeenCalled();
        expect(docToDataflow(server.doc).nodes[0].content).toBe("# refused\nx = 1\n");
    } finally {
        jest.useRealTimers();
    }
});

/*
 * What #1669's tests left out: a wait for the server under fake timers, a
 * waiter at the final refusal, and a lost sync or a dropped socket while the
 * new sync for a refused change is under way.
 */

test("a wait for the server ends unkept at its bound, and one answered first ends kept, its timer gone", async () => {
    jest.useFakeTimers();
    try {
        const server = new FakeServer(DATAFLOW);
        const { socket, provider } = syncedTab(server);
        // The timers the provider keeps of its own (its presence's renewal).
        const own = jest.getTimerCount();

        typeInto(provider.doc, "a");
        let ended: boolean | undefined;
        void provider.whenKept().then((kept) => { ended = kept; });
        expect(jest.getTimerCount()).toBe(own + 1);
        jest.advanceTimersByTime(KEPT_WAIT_MS - 1);
        await Promise.resolve();
        expect(ended).toBeUndefined();
        jest.advanceTimersByTime(1);
        await Promise.resolve();
        expect(ended).toBe(false);
        expect(jest.getTimerCount()).toBe(own);

        typeInto(provider.doc, "b");
        const answered = provider.whenKept();
        expect(jest.getTimerCount()).toBe(own + 1);
        for (const update of sentOf(socket, "update")) server.take(update);
        await expect(answered).resolves.toBe(true);
        expect(jest.getTimerCount()).toBe(own);
    } finally {
        jest.useRealTimers();
    }
});

test("a wait for the server ends unkept at the final refusal, before its bound, its timer gone", async () => {
    jest.useFakeTimers();
    try {
        const server = new FakeServer(DATAFLOW);
        const { socket, provider } = syncedTab(server);
        // The timers the provider keeps of its own (its presence's renewal).
        const own = jest.getTimerCount();

        typeInto(provider.doc, "a");
        let ended: boolean | undefined;
        void provider.whenKept().then((kept) => { ended = kept; });
        sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
        server.start(socket, sentOf(socket, "step1")[1]);
        await Promise.resolve();
        expect(ended).toBeUndefined();
        sentOf(socket, "step2").slice(1)[0].ack?.({ ok: false, error: "invalid_message" });
        await Promise.resolve();

        expect(ended).toBe(false);
        expect(jest.getTimerCount()).toBe(own);
    } finally {
        jest.useRealTimers();
    }
});

test("a lost sync while the new sync's answers are on their way starts one more, once they are all in, and ends kept", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "a");
    sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
    server.start(socket, sentOf(socket, "step1")[1]);
    const [carried] = sentOf(socket, "step2").slice(1);
    // A change made once the new sync was answered goes at once.
    typeInto(provider.doc, "b");
    const [after] = sentOf(socket, "update").slice(1);
    expect(after).toBeDefined();
    // The server lost the tab's sync before it applied either: the new start
    // waits for the answer still out.
    carried.ack?.({ ok: false, error: "not_synced" });
    expect(sentOf(socket, "step1")).toHaveLength(2);
    after.ack?.({ ok: false, error: "not_synced" });

    expect(provider.isKept()).toBe(false);
    const starts = sentOf(socket, "step1");
    expect(starts).toHaveLength(3);
    server.start(socket, starts[2]);
    for (const step2 of sentOf(socket, "step2").slice(2)) server.take(step2);

    expect(provider.isKept()).toBe(true);
    expect(onRefused).not.toHaveBeenCalled();
    expect(sentOf(socket, "step1")).toHaveLength(3);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("bax = 1\n");
});

test("a socket that drops while the new sync's start is unanswered starts it on the next socket, once, and ends kept", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "a");
    sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
    expect(sentOf(socket, "step1")).toHaveLength(2);
    typeInto(provider.doc, "b");
    socket.connected = false;
    provider.detach();

    const again = new FakeSocket();
    provider.attach(again);
    expect(sentOf(again, "step1")).toHaveLength(1);
    expect(serve(server, again, 0)).toEqual([]);

    expect(provider.isKept()).toBe(true);
    expect(onRefused).not.toHaveBeenCalled();
    expect(sentOf(again, "step1")).toHaveLength(1);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("bax = 1\n");
});

test("a socket that drops while the new sync's answer is on its way starts it on the next socket, once, and ends kept", () => {
    const server = new FakeServer(DATAFLOW);
    const onRefused = jest.fn();
    const { socket, provider } = syncedTab(server, { onRefused });

    typeInto(provider.doc, "a");
    sentOf(socket, "update")[0].ack?.({ ok: false, error: "invalid_message" });
    server.start(socket, sentOf(socket, "step1")[1]);
    expect(sentOf(socket, "step2").slice(1)).toHaveLength(1);
    socket.connected = false;
    provider.detach();
    expect(provider.isKept()).toBe(false);

    const again = new FakeSocket();
    provider.attach(again);
    expect(serve(server, again, 0)).toEqual([]);

    expect(provider.isKept()).toBe(true);
    expect(onRefused).not.toHaveBeenCalled();
    expect(sentOf(again, "step1")).toHaveLength(1);
    expect(docToDataflow(server.doc).nodes[0].content).toBe("ax = 1\n");
});
