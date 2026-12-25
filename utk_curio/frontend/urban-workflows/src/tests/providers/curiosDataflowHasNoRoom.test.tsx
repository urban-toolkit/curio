/**
 * An account on one of Curio's dataflows joins no room: the canvas is that
 * tab's alone, and the server refuses such a join. Whose the dataflow is comes
 * with the answer of its load (`owner` of `GET /api/projects/<id>/shared`,
 * `useWorkflowOperations.loadSharedProject`), which `nameDataflow` of
 * `utils/requestHeaders.ts` takes with the name, so `CollaborationProvider`
 * opens no socket for it and closes one that was open. A hosted guest on the
 * same dataflow works on a copy of its own and joins that copy's room, and a
 * dataflow someone else shared is watched from its room, as before.
 *
 * The helper is loaded in each test, so a checkout without it fails each test
 * on its own.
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

/** One of Curio's dataflows, a dataflow of the account's own, and a hosted guest's copy of the first. */
const CURIOS = "3f2c9d10-6b1e-5c4a-9d2e-7a8b9c0d1e2f";
const MINE = "66666666-7777-4888-9999-000000000000";
const COPY = "99999999-8888-5777-a666-555555555555";

let mockProjectId = CURIOS;
const mockStoreListeners = new Set<() => void>();
jest.mock("../../registry/projectPackagesStore", () => ({
  getCurrentProjectId: () => mockProjectId,
  subscribe: (listener: () => void) => {
    mockStoreListeners.add(listener);
    return () => mockStoreListeners.delete(listener);
  },
}));

import { CollaborationProvider } from "../../providers/CollaborationProvider";

type Handler = (payload?: any) => void;
interface FakeSocket {
  handlers: Record<string, Handler[]>;
  emits: Array<{ event: string; payload: any }>;
  disconnect: jest.Mock;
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
    emit(event: string, payload: any) {
      fake.emits.push({ event, payload });
    },
    removeAllListeners: jest.fn(),
    disconnect: jest.fn(),
  };
  return fake;
}

/** The names' module, loaded when a test asks for it. */
const names = (): any => require("../../utils/requestHeaders");

const joins = (socket: FakeSocket) =>
  socket.emits.filter((e) => e.event === "join_session").map((e) => e.payload.projectId);
/** The dataflow each socket's handshake named. */
const named = () => mockIo.mock.calls.map(([, options]) => options.query.dataflow);

const open = () =>
  render(
    <CollaborationProvider>
      <div />
    </CollaborationProvider>,
  );

function connect(socket: FakeSocket) {
  act(() => {
    for (const handler of socket.handlers.connect ?? []) handler();
  });
}

/** Let the provider read its namespace and run what follows from it: a
 *  socket it would open opens by now. */
async function settled() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/** The page moves on to *dataflow*. */
function goTo(dataflow: string) {
  mockProjectId = dataflow;
  window.history.replaceState(null, "", `/dataflow/${dataflow}`);
  act(() => mockStoreListeners.forEach((listener) => listener()));
}

beforeEach(() => {
  sockets = [];
  mockProjectId = CURIOS;
  mockStoreListeners.clear();
  mockIo.mockReset();
  mockIo.mockImplementation(() => {
    const socket = fakeSocket();
    sockets.push(socket);
    return socket;
  });
  window.history.replaceState(null, "", `/dataflow/${CURIOS}`);
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
  names().resetDataflowNames();
});

test("a load that says the dataflow is Curio's opens no socket for it", async () => {
  names().awaitDataflowName(CURIOS);
  open();
  await settled();
  expect(sockets).toHaveLength(0);

  act(() => names().nameDataflow(CURIOS, null, false));
  await settled();
  expect(names().joinsRoom(CURIOS)).toBe(false);
  expect(sockets).toHaveLength(0);

  // Nor does anything the page hears of the same dataflow later.
  goTo(CURIOS);
  await settled();
  expect(sockets).toHaveLength(0);
});

test("a socket that opened before the load answered closes, and none opens again", async () => {
  open();
  await waitFor(() => expect(sockets).toHaveLength(1));
  connect(sockets[0]);

  act(() => names().nameDataflow(CURIOS, null, false));

  expect(sockets[0].disconnect).toHaveBeenCalled();
  await settled();
  expect(sockets).toHaveLength(1);
});

test("the dataflow the page opens after it joins its room", async () => {
  names().nameDataflow(CURIOS, null, false);
  open();
  await settled();
  expect(sockets).toHaveLength(0);

  goTo(MINE);

  await waitFor(() => expect(sockets).toHaveLength(1));
  connect(sockets[0]);
  expect(joins(sockets[0])).toEqual([MINE]);
  expect(names().joinsRoom(MINE)).toBe(true);
});

test("a hosted guest on Curio's dataflow joins the room of its own copy", async () => {
  names().awaitDataflowName(CURIOS);
  open();
  await settled();

  act(() => names().nameDataflow(CURIOS, COPY));

  await waitFor(() => expect(sockets).toHaveLength(1));
  connect(sockets[0]);
  expect(named()).toEqual([COPY]);
  expect(joins(sockets[0])).toEqual([CURIOS]);
});

test("a dataflow someone else shared is watched from its room", async () => {
  names().awaitDataflowName(MINE);
  mockProjectId = MINE;
  window.history.replaceState(null, "", `/dataflow/${MINE}`);
  open();
  await settled();

  act(() => names().nameDataflow(MINE, null));

  await waitFor(() => expect(sockets).toHaveLength(1));
  connect(sockets[0]);
  expect(joins(sockets[0])).toEqual([MINE]);
});

test("a later load says it again: the dataflow joins its room once it is no longer Curio's to the page", async () => {
  names().nameDataflow(CURIOS, null, false);
  open();
  await settled();
  expect(sockets).toHaveLength(0);

  // The same page, now a hosted guest's: its load answers with a copy.
  act(() => names().nameDataflow(CURIOS, COPY));

  await waitFor(() => expect(sockets).toHaveLength(1));
  expect(named()).toEqual([COPY]);
});
