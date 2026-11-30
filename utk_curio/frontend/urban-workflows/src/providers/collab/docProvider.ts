/**
 * Curio's Yjs provider: one tab's doc of one dataflow, synced with the
 * server's over the socket.io connection the room already uses.
 *
 * The protocol is the server's (`collaboration/dataflow_docs.py`): y-protocols'
 * frames (sync 0, with step 1, step 2 and update 0 to 2; awareness 1) as bytes,
 * in the `message` of a `yjs` event, `{projectId, message}`. Its `projectId` is
 * the room's (`roomId`): the dataflow's, or a hosted guest's own copy's.
 *
 * - Once the room has joined the tab, the tab sends sync step 1, naming the
 *   doc it holds. The server answers with step 2, with its own step 1 when the
 *   tab edits, and with everyone's awareness; the ack is `{ok, docId, role}`.
 *   A tab holding another doc than the server's is told `reload`, and starts
 *   again with an empty doc (`onReload`).
 * - The tab's own changes are sent once that ack is in, each as an update
 *   whose ack, `{ok, kept}`, says the server has it: `whenKept` waits for every
 *   one sent. Changes made before it are held and sent after it, at every
 *   start, a reconnect's too: one sent sooner would reach the server ahead of
 *   the changes the start's sync carries, which it builds on, and the doc's
 *   door would refuse it.
 * - An update the server queued behind others is acked `{ok, queued}` at once
 *   and answered once its batch is applied, by a `yjs_kept` message,
 *   `{projectId, answered, kept}`, which answers that many of the tab's
 *   updates. It may come before the `queued` ack of the last one it answers.
 * - Changes sent on a socket that dropped before the server answered them,
 *   and those of a sync the server lost, may not be the server's: they are
 *   not kept until the next start's sync has carried what the server lacks.
 * - A change the doc's door refuses (`invalid_message`) is not the server's,
 *   and the tab's doc no longer matches the server's, so its next changes
 *   would be refused too. The tab's changes wait in it while the answers to
 *   what it sent before come in, refused too as they come; then one new sync
 *   carries what the server lacks, and they go after it. A refusal of what
 *   that sync carried ends it: the tab says so (`onRefused`), and sends none
 *   of its changes again until the page reloads (`refused`).
 * - A watcher's tab never sends a change: the server would drop it anyway.
 * - Awareness is the tab's presence (`y-protocols/awareness`): its own state is
 *   sent at every change and every renewal, everyone else's comes from the
 *   server, and a disconnect clears them. A provider that is destroyed while
 *   its socket stays (the doc started again) clears its own for the others.
 *   The tab's presence keeps the client id its awareness was made with, which
 *   the server binds to this tab's person: Yjs gives the doc another one when
 *   someone else's struct under it comes in, and the presence stays.
 */
import * as Y from "yjs";
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";
import * as awarenessProtocol from "y-protocols/awareness";

import { DOC_EVENT, DOC_KEPT_EVENT } from "./docMapping";

/** The slice of a socket.io client socket the provider drives. */
export interface DocSocket {
    connected: boolean;
    emit(event: string, payload: unknown, ack?: (answer: any) => void): unknown;
    on(event: string, handler: (payload: any) => void): unknown;
    off(event: string, handler: (payload: any) => void): unknown;
}

/** What a sync's start or an update was answered with. */
export interface SyncAck {
    ok: boolean;
    error?: string;
    docId?: string;
    role?: string;
    /** The update waits behind others: a `yjs_kept` message answers it. */
    queued?: boolean;
}

/** The answer to updates the server queued, once their batch is applied. */
export interface KeptMessage {
    projectId: string;
    /** How many of this tab's updates it answers. */
    answered: number;
    kept?: Record<string, number>;
    /** How many of them the server refused, by why. */
    refused?: Record<string, number>;
}

export interface DocProviderOptions {
    /** Whether this tab's changes are sent: an owner's and an editor's are. */
    canWrite: boolean;
    /** The id the room's events name, when it is not the dataflow's: a hosted
     *  guest's own copy of it, which its join answered with. */
    roomId?: string;
    /** The doc's id the tab last held, when it starts again on one. */
    docId?: string | null;
    /** The server holds another doc: start again with an empty one. */
    onReload?: (docId: string | null) => void;
    /** The server took this tab's changes no more (its role became a watcher's). */
    onReadOnly?: () => void;
    /** The first sync is done: the doc holds the server's. */
    onSynced?: () => void;
    /** The server refused this tab's change again once a new sync carried
     *  it: none of the tab's changes is sent or kept until the page reloads. */
    onRefused?: () => void;
}

/** How long a wait for the server to keep this tab's changes may take. */
export const KEPT_WAIT_MS = 10000;
/** What a tab says once the server refused its change for good (`onRefused`). */
export const CHANGE_REFUSED_MESSAGE =
    "Your last change could not be kept, and this tab cannot keep any more. "
    + "Reload the page to continue from the saved dataflow. Changes not kept are lost.";
/** How long after a start that failed the tab asks again. */
const RETRY_MS = 1000;

const MESSAGE_SYNC = 0;
const MESSAGE_AWARENESS = 1;

function bytesOf(message: unknown): Uint8Array | null {
    if (message instanceof Uint8Array) return message;
    if (message instanceof ArrayBuffer) return new Uint8Array(message);
    if (ArrayBuffer.isView(message)) {
        const view = message as ArrayBufferView;
        return new Uint8Array(view.buffer, view.byteOffset, view.byteLength);
    }
    return null;
}

export class DataflowDocProvider {
    readonly doc: Y.Doc;
    readonly awareness: awarenessProtocol.Awareness;
    /** The dataflow the canvas opened. */
    readonly projectId: string;
    /** The id this doc's messages name: the dataflow's, or a hosted guest's
     *  own copy's (`DocProviderOptions.roomId`). */
    readonly roomId: string;
    readonly canWrite: boolean;
    /** The id of the doc the server holds, once a sync named it. */
    docId: string | null;
    /** True once the first sync's ack is in. */
    synced = false;

    private socket: DocSocket | null = null;
    private joined = false;
    private started = false;
    /** True once the start on this socket is answered with the server's doc:
     *  until then the tab's changes wait in it (`holding`). */
    private startAnswered = false;
    private destroyed = false;
    private held: Uint8Array[] = [];
    private inFlight = 0;
    /** Sent changes the server may not hold (a socket dropped with some
     *  unanswered, a sync the server lost): the next start's sync carries
     *  them, and until it is answered they are not kept. */
    private unconfirmed = false;
    /** Where the tab is with a change the server's door refused:
     *  - `waiting`: the answers to what it sent before are on their way,
     *    refused too as they come, and its changes wait in it;
     *  - `syncing`: one new sync carries what the server lacks, and its
     *    changes still wait;
     *  - `confirming`: that sync's answer, and the changes sent after it, are
     *    on their way: a refusal now is of what it carried;
     *  - `refused`: the server refused what the new sync carried, and the tab
     *    sends none of its changes again. */
    private refusal: "none" | "waiting" | "syncing" | "confirming" | "refused" = "none";
    private keptWaiters: Array<(kept: boolean) => void> = [];
    private retryTimer: ReturnType<typeof setTimeout> | null = null;
    private readonly options: DocProviderOptions;

    constructor(projectId: string, options: DocProviderOptions) {
        this.projectId = projectId;
        this.roomId = options.roomId || projectId;
        this.options = options;
        this.canWrite = options.canWrite;
        this.docId = options.docId ?? null;
        this.doc = new Y.Doc();
        this.awareness = new awarenessProtocol.Awareness(this.doc);
        this.doc.on("update", this.onDocUpdate);
        this.awareness.on("update", this.onAwarenessUpdate);
    }

    /** Take *socket*, whose room has joined this tab: start the sync on it. */
    attach(socket: DocSocket): void {
        if (this.destroyed) return;
        if (this.socket !== socket) {
            this.socket?.off(DOC_EVENT, this.onMessage);
            this.socket?.off(DOC_KEPT_EVENT, this.onKept);
            this.socket = socket;
            socket.on(DOC_EVENT, this.onMessage);
            socket.on(DOC_KEPT_EVENT, this.onKept);
        }
        this.joined = true;
        this.start();
    }

    /** Whether the server refused this tab's change for good: none of its
     *  changes is kept until the page reloads. */
    get refused(): boolean {
        return this.refusal === "refused";
    }

    /** The socket dropped: nothing is sent until the room joins this tab again,
     *  and everyone else's presence goes. What it carried unanswered is not
     *  kept until the next sync has carried it. */
    detach(): void {
        this.joined = false;
        this.started = false;
        if (this.inFlight > 0) this.unconfirmed = true;
        // The new sync for a refused change went with the socket: the next
        // socket's sync is it.
        if (this.refusal === "syncing" || this.refusal === "confirming") this.refusal = "waiting";
        this.settleInFlight();
        const others = Array.from(this.awareness.getStates().keys()).filter((id) => id !== this.awareness.clientID);
        if (others.length) awarenessProtocol.removeAwarenessStates(this.awareness, others, this);
    }

    /** The room's listeners left the socket (its tab left the dataflow): listen
     *  again for the server's answers to this tab's changes, which are waited
     *  for before the socket closes. */
    listenAgain(): void {
        const socket = this.socket;
        if (!socket || this.destroyed) return;
        socket.off(DOC_EVENT, this.onMessage);
        socket.off(DOC_KEPT_EVENT, this.onKept);
        socket.on(DOC_EVENT, this.onMessage);
        socket.on(DOC_KEPT_EVENT, this.onKept);
    }

    destroy(): void {
        if (this.destroyed) return;
        // A doc started again on the same socket is another client, so the
        // others drop this one's presence now, its pointer among it: the
        // server would keep it until the socket goes.
        if (this.socket?.connected) this.awareness.setLocalState(null);
        this.destroyed = true;
        if (this.retryTimer) clearTimeout(this.retryTimer);
        this.socket?.off(DOC_EVENT, this.onMessage);
        this.socket?.off(DOC_KEPT_EVENT, this.onKept);
        this.doc.off("update", this.onDocUpdate);
        this.awareness.off("update", this.onAwarenessUpdate);
        this.awareness.destroy();
        this.settleInFlight();
        this.doc.destroy();
    }

    /** Resolves once the server has kept every change this tab sent, or after
     *  `KEPT_WAIT_MS`. Whether it was kept. */
    whenKept(timeoutMs: number = KEPT_WAIT_MS): Promise<boolean> {
        if (!this.canWrite || this.destroyed) return Promise.resolve(true);
        if (this.refused) return Promise.resolve(false);
        if (this.isKept()) return Promise.resolve(true);
        return new Promise<boolean>((resolve) => {
            let done = false;
            const timer = setTimeout(() => {
                if (done) return;
                done = true;
                resolve(false);
            }, timeoutMs);
            this.keptWaiters.push((kept) => {
                if (done) return;
                done = true;
                clearTimeout(timer);
                resolve(kept);
            });
        });
    }

    /** Whether every change this tab made is with the server. */
    isKept(): boolean {
        return this.refusal === "none" && this.synced && !this.unconfirmed && this.inFlight === 0
            && this.held.length === 0;
    }

    private start(): void {
        const socket = this.socket;
        if (!socket || !this.joined || this.started || this.destroyed) return;
        this.started = true;
        this.startAnswered = false;
        // Every update sent before a refused change is answered: this sync is
        // the one that carries what the server lacks.
        if (this.refusal === "waiting" && this.inFlight === 0) this.refusal = "syncing";
        const encoder = encoding.createEncoder();
        encoding.writeVarUint(encoder, MESSAGE_SYNC);
        syncProtocol.writeSyncStep1(encoder, this.doc);
        const payload: Record<string, unknown> = {
            projectId: this.roomId,
            message: encoding.toUint8Array(encoder),
        };
        if (this.docId) payload.docId = this.docId;
        socket.emit(DOC_EVENT, payload, (ack: SyncAck) => this.onStarted(socket, ack));
    }

    private onStarted(socket: DocSocket, ack: SyncAck): void {
        if (this.destroyed || socket !== this.socket) return;
        if (ack && ack.ok) {
            const first = !this.synced;
            this.docId = ack.docId ?? this.docId;
            this.synced = true;
            this.startAnswered = true;
            // The server's step 1 came before this answer, and what it lacked
            // of this tab's changes went in answer to it, counted in flight.
            this.unconfirmed = false;
            // The new sync for a refused change: what waited goes after it.
            if (this.refusal === "syncing") this.refusal = "confirming";
            this.sendHeld();
            this.sendAwareness();
            if (first) this.options.onSynced?.();
            this.afterAnswers();
            return;
        }
        this.started = false;
        if (ack && ack.error === "reload") {
            this.options.onReload?.(ack.docId ?? null);
            return;
        }
        // The server could not open the doc now (a dataflow being written, a
        // join that has not landed): ask again in a moment.
        if (this.retryTimer) clearTimeout(this.retryTimer);
        this.retryTimer = setTimeout(() => {
            this.retryTimer = null;
            this.start();
        }, RETRY_MS);
    }

    private onMessage = (payload: any): void => {
        if (this.destroyed || !payload || payload.projectId !== this.roomId) return;
        const bytes = bytesOf(payload.message);
        if (!bytes || bytes.length === 0) return;
        const decoder = decoding.createDecoder(bytes);
        const kind = decoding.readVarUint(decoder);
        if (kind === MESSAGE_SYNC) {
            const encoder = encoding.createEncoder();
            encoding.writeVarUint(encoder, MESSAGE_SYNC);
            const step = syncProtocol.readSyncMessage(decoder, encoder, this.doc, this);
            // The server's step 1: what it lacks of this tab's changes, which a
            // tab whose change the server refused for good sends no more.
            if (step === syncProtocol.messageYjsSyncStep1 && this.canWrite && !this.refused
                && encoding.length(encoder) > 1) {
                this.send(encoding.toUint8Array(encoder));
            }
        } else if (kind === MESSAGE_AWARENESS) {
            awarenessProtocol.applyAwarenessUpdate(this.awareness, decoding.readVarUint8Array(decoder), this);
        }
    };

    /** The server applied a batch that held some of this tab's queued updates. */
    private onKept = (payload: KeptMessage): void => {
        if (this.destroyed || !payload || payload.projectId !== this.roomId) return;
        const answered = Math.max(0, Number(payload.answered) || 0);
        this.inFlight = Math.max(0, this.inFlight - answered);
        const refused = payload.refused ?? {};
        if (refused.read_only) {
            this.options.onReadOnly?.();
        } else if (refused.not_synced) {
            this.lostSync();
        } else if (refused.invalid_message) {
            this.refusedChange();
        }
        this.afterAnswers();
    };

    /** The server lost this tab's sync (a backend that restarted): a new one
     *  carries what its updates brought. */
    private lostSync(): void {
        this.unconfirmed = true;
        if (this.refusal === "syncing" || this.refusal === "confirming") {
            // The new sync for a refused change went with it: another starts
            // once every answer is in.
            this.refusal = "waiting";
            return;
        }
        if (this.refusal === "waiting") return;
        this.started = false;
        this.start();
    }

    /** The doc's door refused one of this tab's updates (`invalid_message`). */
    private refusedChange(): void {
        if (this.refusal === "none") {
            // Not the server's, and the tab's doc no longer matches the
            // server's: its changes wait in it until one new sync, once every
            // update sent before is answered, carries what the server lacks.
            this.refusal = "waiting";
        } else if (this.refusal === "syncing" || this.refusal === "confirming") {
            // Refused again, though the new sync carried what the server
            // lacked: no change of this tab's can be kept.
            this.refusal = "refused";
            this.notifyKept(false);
            this.options.onRefused?.();
        }
        // While waiting, it is an update sent before the new sync, which
        // carries it; once refused, there is nothing more to do.
    }

    /** After an answer or a sync's start: a refused change's next step, then
     *  the waits for the server that are over. */
    private afterAnswers(): void {
        if (this.inFlight === 0) {
            if (this.refusal === "waiting") {
                this.started = false;
                this.start();
            } else if (this.refusal === "confirming") {
                this.refusal = "none";
            }
        }
        this.notifyKept();
    }

    /** Whether this tab's changes wait in it: for its start's answer, for a
     *  refused change's new sync, or for good. */
    private holding(): boolean {
        return !this.startAnswered
            || this.refusal === "waiting" || this.refusal === "syncing" || this.refusal === "refused";
    }

    private onDocUpdate = (update: Uint8Array, origin: unknown): void => {
        if (this.destroyed || origin === this || !this.canWrite) return;
        if (!this.synced || !this.joined || !this.socket?.connected || this.holding()) {
            this.held.push(update);
            return;
        }
        this.sendUpdate(update);
    };

    private onAwarenessUpdate = (
        { added, updated, removed }: { added: number[]; updated: number[]; removed: number[] },
        origin: unknown,
    ): void => {
        if (origin === this) return;
        const own = this.awareness.clientID;
        if ([...added, ...updated, ...removed].includes(own)) this.sendAwareness();
    };

    private sendHeld(): void {
        if (!this.held.length || this.holding()) return;
        const held = this.held;
        this.held = [];
        this.sendUpdate(Y.mergeUpdates(held));
    }

    private sendUpdate(update: Uint8Array): void {
        const encoder = encoding.createEncoder();
        encoding.writeVarUint(encoder, MESSAGE_SYNC);
        syncProtocol.writeUpdate(encoder, update);
        this.send(encoding.toUint8Array(encoder));
    }

    private send(message: Uint8Array): void {
        const socket = this.socket;
        if (!socket) return;
        this.inFlight += 1;
        let answered = false;
        socket.emit(DOC_EVENT, { projectId: this.roomId, message }, (ack: SyncAck) => {
            if (answered) return;
            answered = true;
            // Queued behind others: its yjs_kept message answers it.
            if (ack && ack.ok && ack.queued) return;
            this.inFlight = Math.max(0, this.inFlight - 1);
            if (this.destroyed) return;
            if (ack && !ack.ok) {
                if (ack.error === "read_only") {
                    this.options.onReadOnly?.();
                } else if (ack.error === "not_synced" && socket === this.socket) {
                    this.lostSync();
                } else if (ack.error === "invalid_message" && socket === this.socket) {
                    this.refusedChange();
                }
            }
            this.afterAnswers();
        });
    }

    private sendAwareness(): void {
        const socket = this.socket;
        if (!socket || !this.synced || !this.joined || this.destroyed) return;
        const update = awarenessProtocol.encodeAwarenessUpdate(this.awareness, [this.awareness.clientID]);
        const encoder = encoding.createEncoder();
        encoding.writeVarUint(encoder, MESSAGE_AWARENESS);
        encoding.writeVarUint8Array(encoder, update);
        socket.emit(DOC_EVENT, { projectId: this.roomId, message: encoding.toUint8Array(encoder) });
    }

    /** A dropped socket answers none of what it carried: those waits end. */
    private settleInFlight(): void {
        this.inFlight = 0;
        this.notifyKept(false);
    }

    /** End the waits for the server to keep this tab's changes: with *kept*
     *  false, whatever the tab holds; else once it holds nothing unkept. */
    private notifyKept(kept = true): void {
        if (kept && !this.isKept()) return;
        const waiters = this.keptWaiters;
        this.keptWaiters = [];
        for (const waiter of waiters) waiter(kept);
    }
}
