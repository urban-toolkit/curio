/**
 * The lock of a node comes back to the person still in it. A tab asks for the
 * lock of the node its person goes into (`lockNode`) and wants it until the
 * person leaves the node (`unlockNode`). While someone else holds it, an agent
 * writing it among them, the room refuses the tab; once they let go, by an
 * unlock or by leaving the room, the tab asks again, so an agent's next write
 * waits for the person (`agent_peers.py`) as it waits for anyone in a node.
 */
import React from "react";
import { act, render, waitFor } from "@testing-library/react";

const mockIo = jest.fn();
jest.mock("socket.io-client", () => ({
  io: (...args: unknown[]) => mockIo(...args),
}));
jest.mock("../../utils/backendUrl", () => ({
  backendUrl: () => "http://localhost:5002",
}));
jest.mock("../../utils/authApi", () => ({
  getToken: () => "tok",
  authApi: {
    getPublicConfig: () => Promise.resolve({ collab_namespace: "/collab" }),
    getMe: () => Promise.resolve({ id: 7, username: "ana" }),
  },
}));
jest.mock("../../registry/projectPackagesStore", () => ({
  getCurrentProjectId: () => "project-1",
  subscribe: () => () => undefined,
}));

import { CollaborationProvider, useCollab } from "../../providers/CollaborationProvider";

type Handler = (payload?: any) => void;
interface FakeSocket {
  handlers: Record<string, Handler[]>;
  emits: Array<{ event: string; payload: any; ack?: (answer: any) => void }>;
}
let sockets: FakeSocket[] = [];

function fakeSocket(): FakeSocket & Record<string, unknown> {
  const fake: any = {
    handlers: {},
    emits: [],
    connected: true,
    on(event: string, handler: Handler) {
      fake.handlers[event] = fake.handlers[event] || [];
      fake.handlers[event].push(handler);
    },
    off(event: string, handler: Handler) {
      fake.handlers[event] = (fake.handlers[event] || []).filter((h: Handler) => h !== handler);
    },
    emit(event: string, payload: any, ack?: (answer: any) => void) {
      fake.emits.push({ event, payload, ack });
    },
    removeAllListeners: jest.fn(),
    disconnect: jest.fn(),
  };
  return fake;
}

function fire(socket: FakeSocket, event: string, payload?: any) {
  act(() => {
    for (const handler of socket.handlers[event] ?? []) handler(payload);
  });
}

let seen: ReturnType<typeof useCollab>;
const Probe = () => {
  seen = useCollab();
  return null;
};

// Ana's tab, the dataflow's owner, and Ben, an editor in a tab of his own.
const ANA = { user_id: 7, username: "ana", name: "Ana", participant_id: "p-ana", role: "owner" };
const BEN = { user_id: 9, username: "ben", name: "Ben", participant_id: "p-ben", role: "editor" };
/** The Node Builder's lock while it writes a node, as the room names an agent's. */
const AGENTS_LOCK = { user_id: 7, username: "ana", name: "Node Builder", participant_id: "agent-nb", since: 1 };
const BENS_LOCK = { user_id: 9, username: "ben", name: "Ben", participant_id: "p-ben", since: 1 };

/** Ana's tab, joined, with the locks the room holds as it joins. */
async function joined(locks: Record<string, unknown>) {
  render(
    <CollaborationProvider>
      <Probe />
    </CollaborationProvider>,
  );
  await waitFor(() => expect(sockets).toHaveLength(1));
  const socket = sockets[0];
  fire(socket, "connect");
  const join = socket.emits.find((e) => e.event === "join_session");
  expect(join).toBeDefined();
  act(() =>
    join!.ack!({ ok: true, participant_id: "p-ana", role: "owner", snapshot: { users: [ANA, BEN], locks, activity: [] } }),
  );
  return socket;
}

/** The locks of *nodeId* this tab asked for, in order. */
function asked(socket: FakeSocket, nodeId: string) {
  return socket.emits.filter((e) => e.event === "node_lock" && e.payload.nodeId === nodeId).map((e) => e.payload);
}

beforeEach(() => {
  sockets = [];
  mockIo.mockReset();
  mockIo.mockImplementation(() => {
    const socket = fakeSocket();
    sockets.push(socket);
    return socket;
  });
});

test("a node let go while this tab's person is still in it is asked for again, and only that node", async () => {
  const socket = await joined({ n1: AGENTS_LOCK });
  // Ana goes into n1 while the Node Builder writes it: the room refuses her.
  act(() => seen.lockNode("n1"));
  expect(asked(socket, "n1")).toEqual([{ projectId: "project-1", nodeId: "n1" }]);

  // A node she is not in, let go, is asked for by no one here.
  fire(socket, "node_locked", { nodeId: "n2", lock: BENS_LOCK });
  fire(socket, "node_unlocked", { nodeId: "n2" });
  expect(asked(socket, "n2")).toEqual([]);

  // The agent lets go of n1 with Ana still in it: her tab asks again.
  fire(socket, "node_unlocked", { nodeId: "n1" });
  expect(seen.lockedNodes.n1).toBeUndefined();
  expect(asked(socket, "n1")).toEqual([
    { projectId: "project-1", nodeId: "n1" },
    { projectId: "project-1", nodeId: "n1" },
  ]);

  // The room gives it to her; once she leaves the node, its unlock asks nothing.
  fire(socket, "node_locked", { nodeId: "n1", lock: { user_id: 7, username: "ana", name: "Ana", participant_id: "p-ana", since: 2 } });
  act(() => seen.unlockNode("n1"));
  fire(socket, "node_unlocked", { nodeId: "n1" });
  expect(asked(socket, "n1")).toHaveLength(2);
});

test("a node let go by someone who left the room is asked for again while this tab's person is in it", async () => {
  const socket = await joined({ n1: BENS_LOCK, n3: BENS_LOCK });
  act(() => seen.lockNode("n1"));
  // Ben closes his tab: the room let go of both his locks.
  fire(socket, "user_left", { ...BEN, users: [ANA], released_locks: ["n1", "n3"] });
  expect(seen.lockedNodes).toEqual({});
  expect(asked(socket, "n1")).toHaveLength(2);
  expect(asked(socket, "n3")).toEqual([]);
});
