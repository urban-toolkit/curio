/**
 * A doc's client id is bound on the server to the person who first named it
 * (`collaboration/client_ids.py`), so a tab never carries it to another
 * sign-in: `CollaborationProvider` keeps a tab's doc, and its client id, only
 * on a socket of the sign-in the doc was started on. A socket that comes back
 * signed in otherwise starts a doc of its own.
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

import { CollaborationProvider } from "../../providers/CollaborationProvider";
import { useDocBinding } from "../../providers/collab/docContext";
import type { DocBinding } from "../../providers/collab/docContext";

type Handler = (payload?: any) => void;
interface FakeSocket {
  handlers: Record<string, Handler[]>;
  emits: Array<{ event: string; payload: any; ack?: (answer: any) => void }>;
  auth?: { token?: string };
}
let sockets: FakeSocket[] = [];

function fakeSocket(auth: { token?: string } | undefined): FakeSocket {
  const fake: any = {
    handlers: {},
    emits: [],
    connected: true,
    auth,
    on(event: string, handler: Handler) {
      (fake.handlers[event] ??= []).push(handler);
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

/** Answer the socket's last join. */
function joined(socket: FakeSocket) {
  const join = socket.emits.filter((e) => e.event === "join_session").pop();
  expect(join).toBeDefined();
  act(() => join!.ack!({
    ok: true, participant_id: "p-1", role: "owner",
    snapshot: { users: [{ user_id: 7, username: "ana", participant_id: "p-1", role: "owner" }], locks: {}, activity: [] },
  }));
}

let binding: DocBinding | null = null;
const Probe = () => {
  binding = useDocBinding();
  return null;
};

beforeEach(() => {
  sockets = [];
  binding = null;
  mockIo.mockReset();
  mockIo.mockImplementation((_url: string, options: { auth?: { token?: string } }) => {
    const socket = fakeSocket(options?.auth ? { ...options.auth } : undefined);
    sockets.push(socket);
    return socket;
  });
});

async function connected(): Promise<FakeSocket> {
  render(
    <CollaborationProvider>
      <Probe />
    </CollaborationProvider>,
  );
  await waitFor(() => expect(sockets).toHaveLength(1));
  const socket = sockets[0];
  fire(socket, "connect");
  joined(socket);
  expect(binding).not.toBeNull();
  return socket;
}

test("a socket that comes back signed in as before keeps the tab's doc and its client id", async () => {
  const socket = await connected();
  const first = binding!.provider;

  fire(socket, "disconnect");
  fire(socket, "connect");
  joined(socket);

  expect(binding!.provider).toBe(first);
});

test("a socket that comes back signed in otherwise starts a doc of its own, with a new client id", async () => {
  const socket = await connected();
  const first = binding!.provider;

  fire(socket, "disconnect");
  socket.auth = { token: "tok-of-another-sign-in" };
  fire(socket, "connect");
  joined(socket);

  expect(binding!.provider).not.toBe(first);
  expect(binding!.provider.awareness.clientID).not.toBe(first.awareness.clientID);
});
