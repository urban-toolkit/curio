/**
 * Real-time collaboration provider.
 *
 * It follows the currently-loaded project via
 * ``projectPackagesStore.subscribe``, opening one socket per project id once a
 * tab is signed in, emitting ``join_session`` on connect, and tearing the
 * socket down when the user navigates to a different project (or away from
 * the canvas), once the server has the tab's last change on it. Every
 * backend serves the socket, and the dataflow's Yjs doc travels on it
 * (``collab/docProvider.ts``). Its handshake names the dataflow too, in the
 * ``dataflow`` query argument (``utils/requestHeaders.ts``): a start of
 * several backend processes sends the socket to the process that owns it. A
 * hosted guest's canvas of an example names its own copy there, the room it
 * joins, which the server keeps on the process the copy's id names: a
 * dataflow a hosted guest's canvas is loading gets its socket once its load
 * has answered with the id the page names it by (``dataflowNameKnown``), and
 * a socket the room refused opens again when that id changes. An account on
 * one of Curio's dataflows joins no room, and opens no socket
 * (``joinsRoom``): its canvas is that tab's alone.
 *
 * Identity is anchored in the backend Bearer token sent through the
 * Socket.IO ``auth`` handshake. We never trust user-supplied identity
 * fields in event payloads.
 *
 * The join answers with this tab's participant id and the role its account
 * has on the dataflow: owner, editor (invited by the owner) or watcher. The
 * room's user list carries every participant's role, and this tab's own role
 * is read from its own entry there, so a change the owner makes to the
 * editors reaches it with the list (``roles_changed``). Every "is this me?"
 * compares participant ids (``collab/participants.ts``). A join the server
 * refuses closes the socket for that dataflow, and its canvas stays its own,
 * bound to no doc.
 *
 * The join names the dataflow the canvas opened, and answers with the id the
 * room's events name (``projectId``): the dataflow's, or, for a hosted guest
 * on an example, its own copy's, whose room it owns. The tab's events name
 * that id, and the room's events that name it reach the rest of the page as
 * the dataflow's, which the canvas opened.
 *
 * Once joined, the tab syncs the dataflow's doc, which ``DataflowDocContext``
 * hands the canvas. A change of the tab's role, either way, and a doc the
 * server built anew, start the doc again from the server's. A change the
 * server refused for good (``DataflowDocProvider.refused``) is said in a toast
 * that stays, with a Reload, on every tab that writes the doc, until the tab
 * leaves the dataflow or its doc starts again; a save asked of the tab says
 * it again (``sayRefused``), in the one toast. A Curio with no
 * sign-in (``curio_no_auth``, where the shared guest is signed in for
 * everyone) syncs its saved dataflows' docs as any signed-in tab does.
 *
 * The room's events, the join's and each one after it, are its Activity
 * (``activity``), which the canvas's dock lists: who joined and left, whose
 * role changed, and each agent at work's join and leave.
 */

import React, {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";
import { flushSync } from "react-dom";
import { io, Socket } from "socket.io-client";

import { authApi, getToken } from "../utils/authApi";
import {
    getCurrentProjectId,
    subscribe as subscribeProject,
} from "../registry/projectPackagesStore";
import { backendUrl } from "../utils/backendUrl";
import { collabSocketTarget } from "../utils/collabSocketTarget";
import {
    dataflowName,
    dataflowNameKnown,
    joinsRoom,
    socketQuery,
    subscribeDataflowNames,
} from "../utils/requestHeaders";
import { roleIn, writesDoc, type RoomRole } from "./collab/participants";
import { CHANGE_REFUSED_MESSAGE, DataflowDocProvider, KEPT_WAIT_MS } from "./collab/docProvider";
import { useOptionalToastContext } from "./ToastProvider";
import {
    ATTACHMENTS_CHANGED_EVENT,
    CONNECTION_DROPPED_EVENT,
    DataflowDocContext,
    type DocBinding,
} from "./collab/docContext";
import { HISTORY_CHANGED_EVENT } from "./history/serverHistory";
import { EDITOR_REQUESTS_CHANGED_EVENT } from "../services/editorRequests";
import { RUN_STARTED_EVENT } from "../services/runs/runsApi";
import { remoteCursorStyle } from "./collab/presence";
import { useAgentsWriting } from "./collab/agentHolds";
import { AGENT_CHAT_CHANGED_EVENT, AGENT_TURN_EVENT } from "./agents/turnAsks";

export type { RoomRole } from "./collab/participants";

const BACKEND_URL = backendUrl();
// The backend's --collab-namespace, until /api/config/public reports it.
const DEFAULT_NAMESPACE = "/collab";

/**
 * Close *socket* and drop *provider*, the doc this tab held on it, once the
 * server has every change the tab sent (at most `KEPT_WAIT_MS`): a leave that
 * asked nothing, the browser's Back among them, never drops a change still on
 * its way, which the server refuses once its socket has gone. Its presence
 * (its cursor, the node it edits) goes at once all the same, and the socket
 * listens for nothing but the doc's answers meanwhile. Its locks go one way
 * only: with its socket, which the server lets go of them for and names them
 * to the room (``user_left``'s ``released_locks``).
 */
function retire(socket: Socket | null, provider: DataflowDocProvider | null): void {
    const close = () => {
        provider?.destroy();
        if (!socket) return;
        try {
            socket.removeAllListeners();
            socket.disconnect();
        } catch {
            /* socket already gone */
        }
    };
    if (!socket || !provider || !socket.connected || provider.isKept()) {
        close();
        return;
    }
    try {
        provider.awareness.setLocalState(null);
        socket.removeAllListeners();
    } catch {
        /* socket already gone */
    }
    provider.listenAgain();
    void provider.whenKept(KEPT_WAIT_MS).then(close, close);
}
/** The sign-in *socket*'s handshake names: the token of its `auth`. */
function signInOf(socket: Socket): string | undefined {
    const auth: unknown = (socket as { auth?: unknown }).auth;
    if (!auth || typeof auth !== "object") return undefined;
    const token = (auth as { token?: unknown }).token;
    return typeof token === "string" ? token : undefined;
}

/** The style element that colors everyone else's cursor in the code editors. */
const CURSOR_STYLE_ID = "curio-remote-cursors";
/** How many of the room's events a tab keeps, as the server does
 *  (``room_state.ACTIVITY_CAP``). */
const ACTIVITY_CAP = 200;

export interface CollabUser {
    user_id: number;
    username: string;
    name?: string;
    profile_image?: string | null;
    /** This participant's id in the room: one per tab. */
    participant_id?: string;
    role?: RoomRole;
    /** A tab of the shared guest account: its number in the room. */
    guest_number?: number;
}

export interface NodeLock {
    user_id: number;
    username: string;
    name?: string;
    /** The participant that holds the lock. */
    participant_id?: string;
    since: number;
    /** A tab of the shared guest account's lock: its number in the room. */
    guest_number?: number;
}

export interface ActivityEntry {
    kind: string;
    ts: number;
    payload: Record<string, unknown>;
}

/** Listener callback for "a peer applied a remote change" events. */
export type RemoteHandler<T = unknown> = (payload: T) => void;

/** Who a join's or a leave's Activity names, as the server records it
 *  (``events.py``): the account, its name and, for a tab of the shared guest
 *  account, its number in the room. */
function activityWho(user: Partial<CollabUser>): Record<string, unknown> {
    const who: Record<string, unknown> = { user_id: user.user_id, username: user.username };
    if (user.name) who.name = user.name;
    if (typeof user.guest_number === "number") who.guest_number = user.guest_number;
    return who;
}

/** *payload*, a room's event, as the page reads it: one that names the room's
 *  id (*roomId*), a hosted guest's own copy, names the dataflow the canvas
 *  opened (*projectId*) instead. Any other is handed on as it came. */
export function asTheDataflows(payload: unknown, roomId: string | undefined, projectId: string | undefined): unknown {
    if (!roomId || !projectId || roomId === projectId) return payload;
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) return payload;
    const named = payload as Record<string, unknown>;
    return named.projectId === roomId ? { ...named, projectId } : payload;
}

/** An agent at work's join and leave in the room, as the server sends and
 *  records them (``agent_peers.JOINED_EVENT`` and ``LEFT_EVENT``). */
const AGENT_EVENTS = ["agent_joined", "agent_left"] as const;

/** The room's events a change to the editors makes: one for each account
 *  whose role changed, as the server records it (``roles.py``). */
export function roleChanges(before: ReadonlyArray<CollabUser>, after: ReadonlyArray<CollabUser>): Array<Record<string, unknown>> {
    const keyOf = (user: CollabUser) => user.participant_id ?? `user:${user.user_id}`;
    const was = new Map(before.map((user) => [keyOf(user), user.role]));
    const told = new Set<number>();
    const changes: Array<Record<string, unknown>> = [];
    for (const user of after) {
        if (!was.has(keyOf(user)) || was.get(keyOf(user)) === user.role || told.has(user.user_id)) continue;
        told.add(user.user_id);
        changes.push({ user_id: user.user_id, username: user.username, name: user.name, role: user.role });
    }
    return changes;
}

export interface CollabContextValue {
    connected: boolean;
    /** This tab's participant id in the room, once its join answered. */
    participantId: string | null;
    /** This tab's role on the dataflow, from its own entry in `users`; null
     *  until it has joined. */
    role: RoomRole | null;
    users: CollabUser[];
    lockedNodes: Record<string, NodeLock>;
    /** The room's events, oldest first: those the join brought, then each as
     *  it comes. */
    activity: ActivityEntry[];

    /** Ask for the lock of the node this tab's person goes into. The room
     *  refuses it while someone else holds it; once they let go, the tab asks
     *  again, until `unlockNode`. */
    lockNode: (nodeId: string) => void;
    /** Let go of the node this tab's person leaves. */
    unlockNode: (nodeId: string) => void;

    /**
     * Subscribe to incoming remote events. Returns an unsubscribe fn.
     * Event names mirror the backend's outgoing events: the room's
     * (``events.py``, ``roles.py``), ``connection_dropped``
     * (``dataflow_docs.py``), ``history_changed`` (``history.py``),
     * ``editor_requests_changed`` (``projects/editor_requests.py``),
     * ``run_started``, a program's run (``runs/routes.py``),
     * ``agent_turn``, each event of an agent's chat turn, and
     * ``agent_chat_changed``, an agent's chat the server changed outside
     * its turns' own events (both ``turns/turn_jobs.py``), which only the
     * owner's and the editors' tabs are told.
     */
    onRemote: (event: string, handler: RemoteHandler) => () => void;
}

const NOOP_VALUE: CollabContextValue = {
    connected: false,
    participantId: null,
    role: null,
    users: [],
    lockedNodes: {},
    activity: [],

    lockNode: () => undefined,
    unlockNode: () => undefined,

    onRemote: () => () => undefined,
};

const CollabContext = createContext<CollabContextValue>(NOOP_VALUE);

/**
 * Hook for any component that wants to talk to the collaboration layer.
 * Safe to call without a provider mounted: it returns a no-op value, so the
 * rest of the app keeps working off the canvas (the dashboard) and in tests.
 */
export function useCollab(): CollabContextValue {
    return useContext(CollabContext);
}

const REMOTE_EVENTS = [
    "user_joined",
    "user_left",
    "roles_changed",
    "node_locked",
    "node_unlocked",
    CONNECTION_DROPPED_EVENT,
    HISTORY_CHANGED_EVENT,
    EDITOR_REQUESTS_CHANGED_EVENT,
    AGENT_TURN_EVENT,
    AGENT_CHAT_CHANGED_EVENT,
    ATTACHMENTS_CHANGED_EVENT,
    RUN_STARTED_EVENT,
] as const;

export const CollaborationProvider: React.FC<{ children: React.ReactNode }> = ({
    children,
}) => {
    const [configLoaded, setConfigLoaded] = useState<boolean>(false);
    const [connected, setConnected] = useState<boolean>(false);
    const [users, setUsers] = useState<CollabUser[]>([]);
    const [lockedNodes, setLockedNodes] = useState<Record<string, NodeLock>>({});
    const [activity, setActivity] = useState<ActivityEntry[]>([]);
    const [participantId, setParticipantId] = useState<string | null>(null);
    // This tab's role is its own entry's in the room's list, so every list
    // the server sends (a join, a leave, a change of editors) keeps it current.
    const role = useMemo(() => roleIn(users, participantId), [users, participantId]);
    // The dataflow's doc on this tab, once the room has joined it.
    const [docBinding, setDocBinding] = useState<DocBinding | null>(null);

    const socketRef = useRef<Socket | null>(null);
    // The id the socket's handshake named its dataflow by (`dataflowName`).
    const socketNameRef = useRef<string | undefined>(undefined);
    // The sign-in of the socket the doc started on (`signInOf`).
    const providerSignInRef = useRef<string | undefined>(undefined);
    const namespaceRef = useRef<string>(DEFAULT_NAMESPACE);
    // The room's list as this tab last drew it, which a change to the editors
    // is read against.
    const usersRef = useRef<CollabUser[]>([]);
    const projectIdRef = useRef<string | undefined>(getCurrentProjectId());
    // The id the room's events name, once the join answered: the dataflow's,
    // or a hosted guest's own copy's.
    const roomIdRef = useRef<string | undefined>(undefined);
    // The dataflow whose room refused this tab, and the id its socket named it
    // by: no socket is opened for it again until another dataflow opens, or
    // the page names this one by another id (a hosted guest's copy's).
    const refusedProjectRef = useRef<string | undefined>(undefined);
    const refusedNameRef = useRef<string | undefined>(undefined);
    const remoteHandlersRef = useRef<Map<string, Set<RemoteHandler>>>(new Map());
    // The nodes this tab's person is in: each asked for its lock
    // (`lockNode`) and not left yet (`unlockNode`). A node of them someone
    // else lets go of is asked for again, so the lock comes back to the
    // person still in it.
    const wantedLocksRef = useRef<Set<string>>(new Set());
    const docProviderRef = useRef<DataflowDocProvider | null>(null);
    // The page's toasts, for a change the server refused for good: none on a
    // page rendered without them.
    const toast = useOptionalToastContext();
    const toastRef = useRef(toast);
    toastRef.current = toast;
    // The toast that says a doc keeps none of this tab's changes, with the
    // doc it describes: it goes with that doc.
    const refusedToastRef = useRef<{ provider: DataflowDocProvider; dismiss?: () => void } | null>(null);

    /** Take down the toast that says *provider* keeps none of this tab's
     *  changes, which no longer describes the page once the doc goes. */
    const forgetRefusal = useCallback((provider: DataflowDocProvider | null) => {
        const said = refusedToastRef.current;
        if (!said || said.provider !== provider) return;
        refusedToastRef.current = null;
        said.dismiss?.();
    }, []);

    // ------------------------------------------------------------------
    // Read the namespace once.
    // ------------------------------------------------------------------
    useEffect(() => {
        let cancelled = false;
        authApi
            .getPublicConfig()
            .then((cfg) => {
                if (cancelled) return;
                namespaceRef.current = cfg.collab_namespace || DEFAULT_NAMESPACE;
                setConfigLoaded(true);
            })
            .catch(() => {
                if (cancelled) return;
                setConfigLoaded(true);
            });
        return () => {
            cancelled = true;
        };
    }, []);

    /** Drop the doc this tab holds. */
    const dropDoc = useCallback(() => {
        const provider = docProviderRef.current;
        docProviderRef.current = null;
        forgetRefusal(provider);
        provider?.destroy();
        setDocBinding(null);
    }, [forgetRefusal]);

    /** Start the dataflow's doc on *socket*, joined to *projectId*'s room, as a
     *  tab with *role*: the doc the tab holds, synced again, unless *fresh*
     *  or the tab's role changed whether it writes (`writesDoc`). *roomId* is
     *  the id the room's events name (the join's `projectId`). */
    const startDoc = useCallback((
        socket: Socket, projectId: string, role: RoomRole | null, fresh = false, roomId: string = projectId,
    ) => {
        const prior = docProviderRef.current;
        const writes = writesDoc(role);
        // The doc's client id is bound on the server to the person who first
        // named it: a socket of another sign-in starts a doc of its own.
        if (!fresh && prior && prior.projectId === projectId && prior.roomId === roomId && prior.canWrite === writes
            && providerSignInRef.current === signInOf(socket)) {
            prior.attach(socket);
            return;
        }
        dropDoc();
        providerSignInRef.current = signInOf(socket);
        const provider: DataflowDocProvider = new DataflowDocProvider(projectId, {
            canWrite: writes,
            roomId,
            onSynced: () => {
                if (docProviderRef.current === provider) setDocBinding({ provider, synced: true });
            },
            // The server holds another doc: this tab starts again from it.
            onReload: () => {
                if (docProviderRef.current !== provider || socketRef.current !== socket) return;
                startDoc(socket, projectId, role, true, roomId);
            },
            // The tab watches now: what it did not send is dropped, and its doc
            // is the server's again.
            onReadOnly: () => {
                if (docProviderRef.current !== provider || socketRef.current !== socket) return;
                startDoc(socket, projectId, "watcher", true, roomId);
            },
            // The doc keeps none of this tab's changes now: the tab says so,
            // an editor's too, which has no save status, and offers the
            // reload that ends it. A save asked of the tab says it again, in
            // the one toast, which a close may have taken down.
            onRefused: () => {
                if (docProviderRef.current !== provider) return;
                forgetRefusal(provider);
                const dismiss = toastRef.current?.showToast(CHANGE_REFUSED_MESSAGE, "error", {
                    action: { label: "Reload", onClick: () => window.location.reload() },
                    stay: true,
                });
                refusedToastRef.current = { provider, dismiss: typeof dismiss === "function" ? dismiss : undefined };
            },
        });
        docProviderRef.current = provider;
        setDocBinding({ provider, synced: false });
        provider.attach(socket);
    }, [dropDoc, forgetRefusal]);

    // ------------------------------------------------------------------
    // Outbound helpers (no-op when not connected; safe to call from any
    // component without guarding).
    // ------------------------------------------------------------------
    const _emit = useCallback(
        (event: string, payload: Record<string, unknown>) => {
            const s = socketRef.current;
            const projectId = roomIdRef.current ?? projectIdRef.current;
            if (!s || !s.connected || !projectId) return;
            s.emit(event, { projectId, ...payload });
        },
        [],
    );

    /** Ask again for the lock of each of *nodeIds* this tab's person is still in. */
    const askAgainFor = useCallback(
        (nodeIds: readonly unknown[]) => {
            for (const nodeId of nodeIds) {
                if (typeof nodeId === "string" && wantedLocksRef.current.has(nodeId)) _emit("node_lock", { nodeId });
            }
        },
        [_emit],
    );

    const closeSocket = useCallback(() => {
        const s = socketRef.current;
        const provider = docProviderRef.current;
        socketRef.current = null;
        socketNameRef.current = undefined;
        docProviderRef.current = null;
        roomIdRef.current = undefined;
        wantedLocksRef.current.clear();
        // The tab leaves the dataflow: a toast of its doc's says nothing of
        // the page now.
        forgetRefusal(provider);
        setDocBinding(null);
        retire(s, provider);
        setConnected(false);
        setParticipantId(null);
        setUsers([]);
        setLockedNodes({});
        setActivity([]);
    }, [forgetRefusal]);

    const installSocketListeners = useCallback(
        (socket: Socket) => {
            socket.on("connect", () => {
                setConnected(true);
                const projectId = projectIdRef.current;
                if (!projectId) return;
                socket.emit(
                    "join_session",
                    { projectId },
                    (ack: {
                        ok: boolean;
                        error?: string;
                        participant_id?: string;
                        role?: RoomRole;
                        /** The id the room's events name: the dataflow's, or
                         *  a hosted guest's own copy's. */
                        projectId?: string;
                        snapshot?: {
                            users: CollabUser[];
                            locks: Record<string, NodeLock>;
                            activity: ActivityEntry[];
                        };
                    }) => {
                        if (ack && ack.ok && ack.snapshot) {
                            const roomId = typeof ack.projectId === "string" && ack.projectId ? ack.projectId : projectId;
                            if (socketRef.current === socket) roomIdRef.current = roomId;
                            setParticipantId(ack.participant_id ?? null);
                            setUsers(ack.snapshot.users);
                            setLockedNodes(ack.snapshot.locks);
                            setActivity(ack.snapshot.activity);
                            if (socketRef.current === socket) {
                                startDoc(socket, projectId, ack.role ?? null, false, roomId);
                            }
                        } else if (ack && ack.ok === false && socketRef.current === socket) {
                            // Refused: this tab is not in the room, so it keeps
                            // no socket for it. Nothing is retried for the
                            // same dataflow by the same name.
                            refusedProjectRef.current = projectId;
                            refusedNameRef.current = socketNameRef.current;
                            closeSocket();
                        }
                    },
                );
            });
            socket.on("disconnect", () => {
                setConnected(false);
                // A reconnected socket is a new participant, named by its next join.
                setParticipantId(null);
                docProviderRef.current?.detach();
            });
            socket.on("connect_error", () => setConnected(false));

            // Activity: the room's events as they come, after those the join
            // brought, as the server records them (``events.py``).
            const recordActivity = (kind: string, payload: Record<string, unknown> = {}) =>
                setActivity((prev) =>
                    [...prev, { kind, ts: Date.now() / 1000, payload }].slice(-ACTIVITY_CAP),
                );

            // Presence
            socket.on("user_joined", (payload: CollabUser & { users: CollabUser[] }) => {
                if (payload && Array.isArray(payload.users)) {
                    setUsers(payload.users);
                    recordActivity("user_joined", { ...activityWho(payload), role: payload.role });
                }
            });
            socket.on("user_left", (payload: CollabUser & { users: CollabUser[] }) => {
                if (payload && Array.isArray(payload.users)) {
                    setUsers(payload.users);
                    recordActivity("user_left", activityWho(payload));
                }
            });
            // An agent at work joins and leaves as the server runs it
            // (``agent_peers.py``), in no list of the room's people: its join
            // names it and who asked it, its leave also what it did (``did``).
            // Each is kept as the server keeps it, so it reads the same as it
            // comes and from a later join's snapshot.
            for (const kind of AGENT_EVENTS) {
                socket.on(kind, (payload: Record<string, unknown>) => {
                    if (payload && typeof payload === "object" && !Array.isArray(payload)) recordActivity(kind, payload);
                });
            }
            // The owner invited or removed an editor: everyone's roles, this
            // tab's among them.
            socket.on("roles_changed", (payload: { users: CollabUser[] }) => {
                if (payload && Array.isArray(payload.users)) {
                    for (const change of roleChanges(usersRef.current, payload.users)) {
                        recordActivity("role_changed", change);
                    }
                    setUsers(payload.users);
                }
            });

            // Locks. Each change is drawn as its message is handled
            // (``flushSync``), as the node an agent's state names turns at
            // once (``collab/agentHolds``). Left to React's next render, an
            // agent's lock could show after the state the agent sent after
            // it, or not at all when a busy page handled the lock, the states
            // and the unlock before React rendered again.
            socket.on(
                "node_locked",
                (payload: { nodeId: string; lock: NodeLock }) => {
                    flushSync(() => setLockedNodes((prev) => ({
                        ...prev,
                        [payload.nodeId]: payload.lock,
                    })));
                },
            );
            // A node let go while this tab's person is still in it, which the
            // room refused this tab while someone else held it (an agent
            // writing it among them), is asked for again: the lock comes back
            // to the person in it, and an agent's next write waits for them.
            socket.on("node_unlocked", (payload: { nodeId: string }) => {
                flushSync(() => setLockedNodes((prev) => {
                    const next = { ...prev };
                    delete next[payload.nodeId];
                    return next;
                }));
                askAgainFor([payload?.nodeId]);
            });
            // A participant that leaves lets go of its locks: the server
            // released them (``room_state.remove_user``) and names them. A
            // node someone took since keeps its new lock. A node this tab's
            // person is in is asked for again.
            socket.on("user_left", (payload: { participant_id?: string; released_locks?: unknown }) => {
                const released = Array.isArray(payload?.released_locks) ? payload.released_locks : [];
                if (released.length === 0 || !payload.participant_id) return;
                flushSync(() => setLockedNodes((prev) => {
                    const next = { ...prev };
                    let dropped = false;
                    for (const nodeId of released) {
                        if (typeof nodeId !== "string" || next[nodeId]?.participant_id !== payload.participant_id) continue;
                        delete next[nodeId];
                        dropped = true;
                    }
                    return dropped ? next : prev;
                }));
                askAgainFor(released);
            });

            // Fan-out to consumer-registered handlers. An event that names a
            // hosted guest's own copy reaches them as the dataflow's, which
            // the canvas opened.
            for (const ev of REMOTE_EVENTS) {
                socket.on(ev, (payload: unknown) => {
                    const handlers = remoteHandlersRef.current.get(ev);
                    if (!handlers) return;
                    const shown = asTheDataflows(payload, roomIdRef.current, projectIdRef.current);
                    for (const h of handlers) {
                        try {
                            h(shown);
                        } catch {
                            /* never let a consumer break the dispatch loop */
                        }
                    }
                });
            }
        },
        [closeSocket, startDoc, askAgainFor],
    );

    const connectFor = useCallback(
        (projectId: string) => {
            closeSocket();
            const token = getToken();
            if (!token) {
                // No token → don't even try; backend would refuse the handshake.
                return;
            }
            const { url, path } = collabSocketTarget(BACKEND_URL, namespaceRef.current);
            const s = io(url, {
                path,
                auth: { token },
                // The dataflow the socket joins, which the page shows, by the
                // id the page names it by, a hosted guest's own copy's: a start
                // of several backend processes sends the socket by it to the
                // process that keeps the room. A connection of its own, since
                // one socket.io-client kept for another dataflow's socket
                // would send that one's.
                query: socketQuery(projectId),
                forceNew: true,
                transports: ["websocket", "polling"],
                reconnection: true,
            });
            socketRef.current = s;
            socketNameRef.current = dataflowName(projectId);
            installSocketListeners(s);
        },
        [closeSocket, installSocketListeners],
    );

    // Follow the current project once the namespace is known. On every
    // project change close the socket and reconnect with the new room.
    // Closing waits only for the server to have this tab's last change
    // (``retire``); the backend's ``disconnect`` handler then releases this
    // sid's locks, emits ``user_left`` to the old room and clears its
    // presence in the doc, so there is nothing else to send first.
    //
    // A dataflow a hosted guest's canvas is loading has no socket until its
    // load answers with the id the page names it by (``dataflowNameKnown``):
    // the guest's copy is kept on the process its own id names, and a socket
    // that named the dataflow would reach another. The id changing, the
    // socket opens again by the new one. A dataflow with no room to join has
    // none, and loses the one it opened before its load said so.
    useEffect(() => {
        if (!configLoaded) return;
        const reconcile = () => {
            const nextId = getCurrentProjectId();
            const prevId = projectIdRef.current;
            projectIdRef.current = nextId;
            if (nextId !== prevId) refusedProjectRef.current = undefined;
            if (!nextId || !joinsRoom(nextId)) {
                closeSocket();
                return;
            }
            if (nextId === prevId && socketRef.current && socketNameRef.current === dataflowName(nextId)) return;
            // The room refused this tab: it stays out until another dataflow
            // opens, or the page names this one by another id.
            if (nextId === refusedProjectRef.current && dataflowName(nextId) === refusedNameRef.current) return;
            if (!dataflowNameKnown(nextId)) {
                // The socket of the dataflow before it closes meanwhile.
                if (nextId !== prevId) closeSocket();
                return;
            }
            connectFor(nextId);
        };
        const unsubProject = subscribeProject(reconcile);
        const unsubNames = subscribeDataflowNames(reconcile);
        reconcile();
        return () => {
            unsubProject();
            unsubNames();
            closeSocket();
        };
    }, [configLoaded, closeSocket, connectFor]);

    // A change of this tab's role, either way, starts the doc again: an
    // editor made a watcher drops what it did not send, and a watcher made an
    // editor takes the server's doc before it writes.
    useEffect(() => {
        const provider = docProviderRef.current;
        const socket = socketRef.current;
        if (!provider || !socket || !role) return;
        if (provider.canWrite !== writesDoc(role)) startDoc(socket, provider.projectId, role, true, provider.roomId);
    }, [role, startDoc]);

    useEffect(() => {
        usersRef.current = users;
    }, [users]);

    // The nodes agents are writing, from their states in the doc's awareness
    // (``collab/agentHolds``), with or without the node's lock.
    useAgentsWriting(docBinding?.provider.awareness);

    // Everyone else's cursor in the code editors, in their color. The style
    // is written only when it changes: a pointer moving on someone's canvas
    // changes their state about 20 times a second, and a style written again
    // has the page work out every element's style again.
    useEffect(() => {
        const awareness = docBinding?.provider.awareness;
        if (!awareness || typeof document === "undefined") return;
        let style = document.getElementById(CURSOR_STYLE_ID) as HTMLStyleElement | null;
        if (!style) {
            style = document.createElement("style");
            style.id = CURSOR_STYLE_ID;
            document.head.appendChild(style);
        }
        const paint = () => {
            const rules = remoteCursorStyle(awareness);
            if (style && style.textContent !== rules) style.textContent = rules;
        };
        paint();
        awareness.on("change", paint);
        return () => {
            awareness.off("change", paint);
            if (style) style.textContent = "";
        };
    }, [docBinding?.provider]);

    // A node's lock, asked for as this tab's person goes into the node and
    // let go as they leave it (``UniversalNode``); wanted until then
    // (``wantedLocksRef``).
    const lockNode = useCallback(
        (nodeId: string) => {
            wantedLocksRef.current.add(nodeId);
            _emit("node_lock", { nodeId });
        },
        [_emit],
    );
    const unlockNode = useCallback(
        (nodeId: string) => {
            wantedLocksRef.current.delete(nodeId);
            _emit("node_unlock", { nodeId });
        },
        [_emit],
    );

    const onRemote = useCallback(
        (event: string, handler: RemoteHandler) => {
            const map = remoteHandlersRef.current;
            let bucket = map.get(event);
            if (!bucket) {
                bucket = new Set();
                map.set(event, bucket);
            }
            bucket.add(handler);
            return () => {
                const b = map.get(event);
                if (!b) return;
                b.delete(handler);
                if (b.size === 0) map.delete(event);
            };
        },
        [],
    );

    const value: CollabContextValue = useMemo(
        () => ({
            connected,
            participantId,
            role,
            users,
            lockedNodes,
            activity,

            lockNode,
            unlockNode,

            onRemote,
        }),
        [
            connected,
            participantId,
            role,
            users,
            lockedNodes,
            activity,
            lockNode,
            unlockNode,
            onRemote,
        ],
    );

    return (
        <CollabContext.Provider value={value}>
            <DataflowDocContext.Provider value={docBinding}>{children}</DataflowDocContext.Provider>
        </CollabContext.Provider>
    );
};
