/**
 * A change the server refuses for good (`CollaborationProvider`,
 * `collab/docProvider.ts`): the doc's door refused it (`invalid_message`), and
 * refused it again once a new sync carried it. Every tab that writes the doc
 * says so, an invited editor's among them, which has no save status: a toast
 * that stays, in Curio's words, with a Reload. The tab starts the sync no
 * more, and sends none of its changes.
 */
import React from "react";
import * as Y from "yjs";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";
import { act, render, screen, waitFor, within } from "@testing-library/react";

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
import { ToastProvider } from "../../providers/ToastProvider";
import { CANVAS_ORIGIN, useDocBinding, type DocBinding } from "../../providers/collab/docContext";

type Handler = (payload?: any) => void;
interface Sent {
  event: string;
  payload: any;
  ack?: (answer: any) => void;
}
interface FakeSocket {
  connected: boolean;
  sent: Sent[];
  fire(event: string, payload?: any): void;
}
let sockets: FakeSocket[] = [];

function fakeSocket(): FakeSocket {
  const handlers: Record<string, Handler[]> = {};
  const fake: any = {
    connected: true,
    sent: [],
    on(event: string, handler: Handler) {
      (handlers[event] ??= []).push(handler);
    },
    off(event: string, handler: Handler) {
      handlers[event] = (handlers[event] ?? []).filter((h) => h !== handler);
    },
    emit(event: string, payload: any, ack?: (answer: any) => void) {
      fake.sent.push({ event, payload, ack });
    },
    removeAllListeners: jest.fn(),
    disconnect: jest.fn(),
    fire(event: string, payload?: any) {
      act(() => {
        for (const handler of handlers[event] ?? []) handler(payload);
      });
    },
  };
  return fake;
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
  mockIo.mockImplementation(() => {
    const socket = fakeSocket();
    sockets.push(socket);
    return socket;
  });
});

/** The doc's messages *socket* sent of one kind: "step1", "step2" or "update". */
function sentOf(socket: FakeSocket, kind: string): Sent[] {
  return socket.sent.filter((sent) => {
    const bytes: Uint8Array | undefined = sent.payload?.message;
    return sent.event === "yjs" && !!bytes && bytes[0] === 0 && ["step1", "step2", "update"][bytes[1]] === kind;
  });
}

/** A tab the room joins as an invited editor, its doc synced with the server's. */
async function joinedAsAnEditor(): Promise<FakeSocket> {
  render(
    <ToastProvider>
      <CollaborationProvider>
        <Probe />
      </CollaborationProvider>
    </ToastProvider>,
  );
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
  await waitFor(() => expect(sockets).toHaveLength(1));
  const socket = sockets[0];
  socket.fire("connect");
  const join = socket.sent.find((sent) => sent.event === "join_session");
  expect(join).toBeDefined();
  const users = [{ user_id: 7, username: "ana", participant_id: "p-1", role: "editor" }];
  act(() => join!.ack!({ ok: true, participant_id: "p-1", role: "editor", snapshot: { users, locks: {}, activity: [] } }));
  const [start] = sentOf(socket, "step1");
  expect(start).toBeDefined();
  act(() => start.ack!({ ok: true, docId: "doc-1", role: "editor" }));
  await waitFor(() => expect(binding?.synced).toBe(true));
  return socket;
}

/** A change from this tab's canvas: the dataflow renamed. */
function renameOnCanvas(name: string) {
  const doc = binding!.provider.doc;
  act(() => {
    doc.transact(() => doc.getMap("dataflow").set("name", JSON.stringify(name)), CANVAS_ORIGIN);
  });
}

/** The server's own step 1, as it sends one to a tab that edits: the tab
 *  answers with what the server lacks. */
function serverStepOne(socket: FakeSocket) {
  const encoder = encoding.createEncoder();
  encoding.writeVarUint(encoder, 0);
  syncProtocol.writeSyncStep1(encoder, new Y.Doc());
  socket.fire("yjs", { projectId: "project-1", message: encoding.toUint8Array(encoder) });
}

test("an editor's change the server refuses again after a new sync carried it is said in a toast with a Reload, and nothing starts the sync again", async () => {
  const socket = await joinedAsAnEditor();

  renameOnCanvas("Renamed");
  const [update] = sentOf(socket, "update");
  expect(update).toBeDefined();
  act(() => update.ack!({ ok: false, error: "invalid_message" }));

  // One new sync, whose answer to the server's step 1 carries the change.
  const starts = sentOf(socket, "step1");
  expect(starts).toHaveLength(2);
  serverStepOne(socket);
  act(() => starts[1].ack!({ ok: true, docId: "doc-1", role: "editor" }));
  const [carried] = sentOf(socket, "step2");
  expect(carried).toBeDefined();
  act(() => carried.ack!({ ok: false, error: "invalid_message" }));

  const toast = await screen.findByRole("alert");
  expect(toast.textContent).toContain("Your last change could not be kept");
  expect(within(toast).getByRole("button", { name: "Reload" })).toBeTruthy();
  expect(toast.querySelector("[title]")).toBeNull();

  // Nothing more goes, and no sync starts again.
  renameOnCanvas("Again");
  expect(sentOf(socket, "update")).toHaveLength(1);
  expect(sentOf(socket, "step1")).toHaveLength(2);
  expect(screen.getAllByRole("alert")).toHaveLength(1);
});
