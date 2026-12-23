/**
 * The server writes into an agent's chat outside any ask: a pick's Source
 * recorded turn, a Solve's or a build's turns, the task one agent hands
 * another, an Undo's card, a cleared chat. It tells the tabs of the
 * dataflow's owner and editors which chat changed (`agent_chat_changed`,
 * `turn_jobs.py`), and each tab that read that chat reads it again: the open
 * chat at once, one it read before when it opens again. A read is the chat
 * whole, so no turn shows twice, the turns of this tab's own ask among them.
 * While a chat the tab already shows is read again, its turns stay on screen,
 * with no "Loading conversation" in their place. What the room tells of
 * another dataflow reads nothing here.
 *
 * A read is the chat whole, but what only this tab holds stays: a message it
 * sent that the server does not hold yet, and an ask of its own the server
 * refused before it kept anything, until the chat is cleared from any tab.
 * Each ask's turns are its own: a reply that streams in after this tab's
 * refused ask grows in its own turn, never in the error's, and an ask whose
 * requests went unanswered, which the server took, shows as the server's,
 * once. A card this tab acts on (Undo, Apply, Dismiss) stays at work until
 * the chat is read after the action, the read the room's word started
 * meanwhile included, and a refusal stays on its card until the user acts on
 * it again, or until someone else's action moves the card on. The card of a
 * network's fixes holds an Undo and a refusal for each fix, and the same is
 * true of each.
 *
 * The room is the real `CollaborationProvider` on a fake socket, so the word
 * reaches the chat only if the provider hands it on.
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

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
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ projectId: "p1", viewerMode: "owner" }),
}));
jest.mock("../../services/packages/packagesApi", () => ({ packagesApi: {} }));
jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: {
    listAttachments: jest.fn(),
    getSession: jest.fn(),
    askTurn: jest.fn(),
    followTurn: jest.fn(),
    stopTurn: jest.fn(),
    withdrawTurn: jest.fn(),
    runAttachmentStream: jest.fn(),
    runAttachment: jest.fn(),
    attach: jest.fn(),
    detachAttachment: jest.fn(),
    updateAttachmentIntent: jest.fn(),
    updateAttachmentTitle: jest.fn(),
    clearSession: jest.fn(),
    applyProposal: jest.fn(),
    dismissProposal: jest.fn(),
    solveAttachmentStream: jest.fn(),
    solveNodeStream: jest.fn(),
    attachJobStream: jest.fn(),
    cancelSolve: jest.fn(),
    undoChange: jest.fn(),
    runNode: jest.fn(),
    validateNode: jest.fn(),
    simulate: jest.fn(),
    cancelSimulate: jest.fn(),
  },
}));

import { agentsApi } from "../../services/agents";
import type { AgentAskView, AgentContentPart, AgentSessionTurn } from "../../services/agents/types";
import { AgentChatPanel } from "../../components/agents/attach/AgentChatPanel";
import { AgentAttachmentsProvider, useAgentAttachmentsContext } from "../../providers/agents";
import { CollaborationProvider } from "../../providers/CollaborationProvider";
import { clearCurrentProject, setCurrentProject } from "../../registry/projectPackagesStore";
import {
  SEVEN_FIXES,
  UNDO_ALL,
  UNDO_ALL_BUT_ONE,
  UNDO_ONE,
  UNDO_REFUSED,
  WHOLE_ANSWER,
  answerTo,
  cardAfter,
  cardWithout,
  type FixesCard,
} from "../_support/networkChanges";

const api = agentsApi as jest.Mocked<typeof agentsApi>;

/** What the server tells the room when it changed one of the dataflow's chats. */
const CHAT_CHANGED = "agent_chat_changed";

const ANA = { kind: "person" as const, account: "7", name: "Ana" };
const BEN = { kind: "person" as const, account: "8", name: "Ben" };

function attachment(attachmentId: string, coord: string, name: string, target: Record<string, unknown>) {
  return {
    attachmentId,
    coord,
    target,
    sessionId: `s-${attachmentId}`,
    revision: 1,
    name,
    category: "data",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: `${name}'s chat`,
    titleEdited: true,
  };
}

const BUILDER = attachment("a1", "agent.curio.dataflow-builder@1", "Dataflow Builder", { kind: "canvas" });
const FINDER = attachment("a2", "agent.curio.dataset-finder@1", "Dataset Finder", {
  kind: "node",
  targetId: "loader",
});
const NODE_BUILDER = attachment("a3", "agent.curio.node-builder@1", "Node Builder", { kind: "node", targetId: "sum" });
const NETWORK_FIXER = attachment("a4", "agent.curio.network-fixer@1", "Network Fixer", { kind: "node", targetId: "map" });

const ASKED = "Load the locations of the Chicago Public Library branches and map them.";
const PAUSED = "CPL branches needs a source. Its Dataset Finder found 4 candidates: pick one with Use this source.";
const TASK = "[Delegated by Dataflow Builder] Find sources for CPL branches.";
const FOUND = "I found 4 candidates for CPL branches. Pick one with Use this source.";
const RECORDED =
  "Source recorded for CPL branches: Chicago Neighborhoods. " +
  "The Dataflow Builder goes on with its plan and builds the loader from this source.";
const SOLVED = "Solved 'CPL branches': PASS after 9 rounds: the trace and the change live in the node's Node Builder.";
const SOLVED_TOO = "Solved 'Branch points': PASS after 1 round: the trace and the change live in the node's Node Builder.";

/** Each chat as the server holds it, which a read of the chat answers, with
 * how many times it was cleared (none when not said). */
let server: Record<string, { turns: AgentSessionTurn[]; asks: AgentAskView[]; clears?: number }> = {};
/** The reads of each chat that wait, answered with the chat as the server
 * held it when it was asked, once let go (`holdNextRead`). */
let held: Record<string, Array<Promise<void>>> = {};

const said = (role: "user" | "agent", text: string): AgentSessionTurn => ({ role, text });
const shown = (turns: AgentSessionTurn[]) => turns.map((t) => `${t.role}:${t.text}`).join("|");

/** The next read of *attachmentId*'s chat waits until it is let go, as an
 * answer slow to come does: it answers with the chat as the server held it
 * when the tab asked. */
function holdNextRead(attachmentId: string): { letGo: () => Promise<void> } {
  let letGo: () => void = () => undefined;
  (held[attachmentId] ??= []).push(new Promise<void>((resolve) => (letGo = resolve)));
  return {
    letGo: async () => {
      await act(async () => {
        letGo();
      });
      await settle();
    },
  };
}

/** How many times this tab read *attachmentId*'s chat. */
const readsOf = (attachmentId: string) =>
  api.getSession.mock.calls.filter(([, attachment]) => attachment === attachmentId).length;

/** What the server answers a request it refuses, as `agentsApi` throws it. */
const refused = (status: number, message: string) => Object.assign(new Error(message), { status });

/** The Node Builder's change to the sum, whose card offers its Undo. */
const CHANGE: AgentContentPart = {
  type: "change",
  changeId: "c1",
  tool: "node.content.write",
  kind: "content",
  summary: "Replaced the content of the Python node · sum",
  preview: "return input_0.sum()",
  status: "applied",
  lines: ["Python · sum"],
  nodeId: "sum",
};
/** An install the Node Builder asked for, whose card waits for Ana's review. */
const PROPOSAL: AgentContentPart = {
  type: "proposal",
  proposalId: "p1",
  tool: "dataset.install",
  summary: "Install dataset · Cities",
  preview: "Cities · csv · imported",
  pins: { datasetId: "imported.cities@1" },
  status: "pending",
};
const REWRITE = "Rewrite the sum.";
const REWRITTEN = "I rewrote the sum, and it needs the Cities dataset.";

/** The status the server holds of the card *id* in *attachmentId*'s chat
 * becomes *status*. */
function setStatus(attachmentId: string, id: string, status: string) {
  server[attachmentId].turns = server[attachmentId].turns.map((turn) =>
    turn.content
      ? {
          ...turn,
          content: turn.content.map((part) => {
            const card = part as { type: string; changeId?: string; proposalId?: string };
            const named = card.type === "change" ? card.changeId : card.type === "proposal" ? card.proposalId : null;
            return named === id ? ({ ...part, status } as AgentContentPart) : part;
          }),
        }
      : turn,
  );
}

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

/** The server sends *event* to this tab's socket. */
function fire(socket: FakeSocket, event: string, payload?: any) {
  act(() => {
    for (const handler of socket.handlers[event] ?? []) handler(payload);
  });
}

/** The server tells the room it changed the chat of *attachmentId*, in a word
 * of its own. */
function chatChanged(socket: FakeSocket, attachmentId: string, projectId = "p1") {
  fire(socket, CHAT_CHANGED, { projectId, attachmentIds: [attachmentId] });
}

/** The room tells this tab one event of an ask on the Dataflow Builder's chat. */
function turnEvent(socket: FakeSocket, askId: string, seq: number, event: string, data: Record<string, unknown>) {
  fire(socket, "agent_turn", { projectId: "p1", attachmentId: "a1", askId, seq, event, data });
}

/** The room answers the tab's last join, naming it *participantId*. */
function joined(socket: FakeSocket, participantId: string) {
  const joins = socket.emits.filter((e) => e.event === "join_session");
  expect(joins.length).toBeGreaterThan(0);
  const users = [{ user_id: 7, username: "ana", participant_id: participantId, role: "owner" }];
  act(() => joins[joins.length - 1].ack!({
    ok: true, participant_id: participantId, role: "owner", snapshot: { users, locks: {}, activity: [] },
  }));
}

async function settle() {
  for (let i = 0; i < 5; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
}

/** What the chat panel shows in place of the turns while it reads its chat. */
const LOADING = "Loading conversation";

/** The chat this tab shows, as its panel shows it (`AgentChatPanel`'s
 * `loadingHistory`), and the rail that opens one. */
const Chat: React.FC = () => {
  const ctx = useAgentAttachmentsContext();
  if (!ctx) return null;
  const open = ctx.selectedId;
  const shownTurns = !open ? "" : ctx.hydratingId === open ? LOADING : shown(ctx.transcripts[open] ?? []);
  return (
    <div>
      <button onClick={() => ctx.openChat("a1")}>Dataflow Builder</button>
      <button onClick={() => ctx.openChat("a2")}>Dataset Finder</button>
      <button onClick={() => ctx.openChat("a3")}>Node Builder</button>
      <button onClick={() => ctx.openChat("a4")}>Network Fixer</button>
      <button onClick={() => ctx.closeChat()}>Close</button>
      <button onClick={() => void ctx.sendMessage("a1", "Build it.")}>Send</button>
      <button onClick={() => void ctx.clearConversation("a1")}>Clear the Dataflow Builder's chat</button>
      <div data-testid="open">{open ?? "none"}</div>
      <div data-testid="turns">{shownTurns}</div>
      <div data-testid="errors">
        {open ? (ctx.transcripts[open] ?? []).filter((t) => t.error).map((t) => t.text).join("|") : ""}
      </div>
      <div data-testid="run-status">{ctx.runStatus["a1"]?.phase ?? "none"}</div>
    </div>
  );
};

/** The chat this tab shows, drawn as the dock draws it (`AgentDockOverlay`):
 * its cards with their Undo, Apply and Dismiss, and why the server refused
 * one. */
const Panel: React.FC = () => {
  const ctx = useAgentAttachmentsContext();
  const open = ctx?.selectedId ?? null;
  const openAttachment = ctx?.attachments.find((a) => a.attachmentId === open) ?? null;
  if (!ctx || !open || !openAttachment) return null;
  return (
    <MemoryRouter>
      <AgentChatPanel
        attachment={openAttachment}
        turns={ctx.transcripts[open] ?? []}
        loadingHistory={ctx.hydratingId === open}
        onSend={(message) => ctx.sendMessage(open, message)}
        onClose={ctx.closeChat}
        onUndoChange={(changeId, ...how) => ctx.undoChange(open, changeId, ...how)}
        onApplyProposal={(proposalId) => ctx.applyProposal(open, proposalId)}
        onDismissProposal={(proposalId) => ctx.dismissProposal(open, proposalId)}
        refusals={ctx.refusals?.[open]}
      />
    </MemoryRouter>
  );
};

const turns = () => screen.getByTestId("turns").textContent;
/** The open chat's turns styled as an error, by their text. */
const errors = () => screen.getByTestId("errors").textContent;
/** The open chat's card of the Node Builder's change, and of its install. */
const changeCard = () => screen.getByRole("group", { name: `Change: ${(CHANGE as { summary: string }).summary}` });
const reviewCard = () =>
  screen.getByRole("group", { name: `Review proposal: ${(PROPOSAL as { summary: string }).summary}` });

/** Ana's tab on dataflow p1, in its room, its agents listed once, showing
 * the open chat as the harness above does, and as *panel* draws it. */
async function anasTabInTheRoom(panel: React.ReactNode = null): Promise<FakeSocket> {
  render(
    <CollaborationProvider>
      <AgentAttachmentsProvider>
        <Chat />
        {panel}
      </AgentAttachmentsProvider>
    </CollaborationProvider>,
  );
  await waitFor(() => expect(sockets).toHaveLength(1));
  const socket = sockets[0];
  fire(socket, "connect");
  joined(socket, "p-1");
  await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
  await settle();
  return socket;
}

/** Ana opens the chat of *name* from the rail, and it shows *expected*. */
async function opens(name: string, attachmentId: string, expected: string) {
  fireEvent.click(screen.getByRole("button", { name }));
  await waitFor(() => expect(screen.getByTestId("open").textContent).toBe(attachmentId));
  await waitFor(() => expect(turns()).toBe(expected));
}

beforeEach(() => {
  jest.clearAllMocks();
  sockets = [];
  held = {};
  mockIo.mockReset();
  mockIo.mockImplementation(() => {
    const socket = fakeSocket();
    sockets.push(socket);
    return socket;
  });
  setCurrentProject("p1", []);
  server = {
    a1: { turns: [said("user", ASKED), said("agent", PAUSED)], asks: [] },
    a2: { turns: [said("user", TASK), said("agent", FOUND)], asks: [] },
    a3: {
      turns: [
        said("user", REWRITE),
        { role: "agent", text: REWRITTEN, content: [CHANGE, PROPOSAL] },
      ],
      asks: [],
    },
  };
  api.listAttachments.mockResolvedValue({ attachments: [BUILDER, FINDER] } as never);
  api.getSession.mockImplementation(async (_projectId: string, attachmentId: string) => {
    const answer = {
      attachmentId,
      sessionId: `s-${attachmentId}`,
      turns: [...(server[attachmentId]?.turns ?? [])],
      asks: [...(server[attachmentId]?.asks ?? [])],
      clears: server[attachmentId]?.clears ?? 0,
    };
    const waits = held[attachmentId]?.shift();
    if (waits) await waits;
    return answer as never;
  });
  api.askTurn.mockImplementation(async (_p, attachmentId, askId) => ({ askId, attachmentId, state: "running" }));
});

afterEach(() => {
  clearCurrentProject();
});

test("an open chat shows each turn the server appends to it, once, with no reload", async () => {
  const socket = await anasTabInTheRoom();
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ben picks the loader's source in his tab: the server says it in this
  // chat, then the Builder goes on and says it solved the loader, and the
  // room is told each time. The chat's turns stay on screen while it is read.
  server.a1.turns.push(said("agent", RECORDED));
  chatChanged(socket, "a1");
  expect(turns()).toBe(before);
  server.a1.turns.push(said("agent", SOLVED));
  chatChanged(socket, "a1");
  expect(turns()).toBe(before);

  const after = `${before}|agent:${RECORDED}|agent:${SOLVED}`;
  await waitFor(() => expect(turns()).toBe(after));
  await settle();
  expect(turns()).toBe(after);

  // What the room tells of another dataflow reads nothing here.
  const reads = api.getSession.mock.calls.length;
  chatChanged(socket, "a1", "p2");
  await settle();
  expect(api.getSession).toHaveBeenCalledTimes(reads);
});

test("a chat read before shows the turns the server appended while it was not open, when it opens again", async () => {
  const socket = await anasTabInTheRoom();
  const finder = `user:${TASK}|agent:${FOUND}`;
  await opens("Dataset Finder", "a2", finder);
  // The rail moves Ana to the Builder's chat.
  await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);

  // Ben's pick says the source is recorded in the Finder's chat too.
  server.a2.turns.push(said("agent", RECORDED));
  chatChanged(socket, "a2");
  await settle();

  // Ana opens the Finder's chat again from the rail: its turns show while it
  // is read, then the one the server appended.
  fireEvent.click(screen.getByText("Dataset Finder"));
  expect(screen.getByTestId("open").textContent).toBe("a2");
  expect(turns()).toBe(finder);
  await waitFor(() => expect(turns()).toBe(`${finder}|agent:${RECORDED}`));

  // Closed, it misses nothing either.
  fireEvent.click(screen.getByText("Close"));
  await waitFor(() => expect(screen.getByTestId("open").textContent).toBe("none"));
  server.a2.turns.push(said("agent", SOLVED));
  chatChanged(socket, "a2");
  await settle();
  await opens("Dataset Finder", "a2", `${finder}|agent:${RECORDED}|agent:${SOLVED}`);
});

test("this tab's own ask, and the turns the server appends to its chat meanwhile and after it, each show once", async () => {
  const socket = await anasTabInTheRoom();
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ana asks the Builder, and the room brings her ask's events.
  await act(async () => {
    fireEvent.click(screen.getByText("Send"));
  });
  const askId = api.askTurn.mock.calls[0][2];
  turnEvent(socket, askId, 0, "asked", { by: ANA, message: "Build it.", askedAt: 1, waiting: false });
  turnEvent(socket, askId, 1, "started", { startedAt: 2 });
  turnEvent(socket, askId, 2, "execution", { executionId: "e9" });
  turnEvent(socket, askId, 3, "delta", { text: "Building" });
  expect(turns()).toBe(`${before}|user:Build it.|agent:Building`);

  // A build's Solve says a node is solved in this chat while her turn runs.
  server.a1 = {
    turns: [...server.a1.turns, said("agent", SOLVED_TOO)],
    asks: [{
      askId, by: ANA, message: "Build it.", state: "running", askedAt: 1, startedAt: 2, seq: 3, text: "Building",
      events: [{ seq: 2, event: "execution", data: { executionId: "e9" } }],
    }],
  };
  chatChanged(socket, "a1");
  expect(turns()).toBe(`${before}|user:Build it.|agent:Building`);
  await waitFor(() => expect(turns()).toBe(`${before}|agent:${SOLVED_TOO}|user:Build it.|agent:Building`));

  // Her turn ends: the server holds its exchange.
  turnEvent(socket, askId, 4, "delta", { text: " the map." });
  server.a1 = {
    turns: [
      ...server.a1.turns,
      { role: "user", text: "Build it.", by: ANA },
      {
        role: "agent",
        text: "Building the map.",
        execution: { executionId: "e9", usage: null, status: "ok", durationMs: 5 },
      },
    ],
    asks: [],
  };
  turnEvent(socket, askId, 5, "done", { reply: "Building the map.", executionId: "e9", usage: null });
  expect(screen.getByTestId("run-status").textContent).toBe("done");

  // Then the pick's Source recorded turn lands in her chat.
  server.a1.turns.push(said("agent", RECORDED));
  chatChanged(socket, "a1");
  expect(turns()).toBe(`${before}|agent:${SOLVED_TOO}|user:Build it.|agent:Building the map.`);

  const after = `${before}|agent:${SOLVED_TOO}|user:Build it.|agent:Building the map.|agent:${RECORDED}`;
  await waitFor(() => expect(turns()).toBe(after));
  await settle();
  expect(turns()).toBe(after);
  expect(screen.getByTestId("run-status").textContent).toBe("done");
});

test("a word that names several chats reads the open one at once, and each other one this tab read when it opens", async () => {
  const socket = await anasTabInTheRoom();
  const finder = `user:${TASK}|agent:${FOUND}`;
  await opens("Dataset Finder", "a2", finder);
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ben's pick writes its Source recorded turn into the Builder's chat and
  // the Finder's in one wait of the room's: one word names both.
  server.a1.turns.push(said("agent", RECORDED));
  server.a2.turns.push(said("agent", RECORDED));
  fire(socket, CHAT_CHANGED, { projectId: "p1", attachmentIds: ["a1", "a2"] });
  await waitFor(() => expect(turns()).toBe(`${before}|agent:${RECORDED}`));
  await opens("Dataset Finder", "a2", `${finder}|agent:${RECORDED}`);
});

test("a chat whose read is in flight when the room names it, though not open, is read once more after that read", async () => {
  const socket = await anasTabInTheRoom();
  const finder = `user:${TASK}|agent:${FOUND}`;
  // Ana opens the Finder's chat, whose first read is slow, and moves on to
  // the Builder's before it lands.
  const first = holdNextRead("a2");
  fireEvent.click(screen.getByRole("button", { name: "Dataset Finder" }));
  await waitFor(() => expect(screen.getByTestId("open").textContent).toBe("a2"));
  expect(turns()).toBe(LOADING);
  await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);

  // The server writes into the Finder's chat after it answered that read.
  server.a2.turns.push(said("agent", RECORDED));
  chatChanged(socket, "a2");
  await first.letGo();
  await waitFor(() => expect(readsOf("a2")).toBe(2));
  await settle();

  // Opened again, the Finder's chat shows the turn at once, with no read.
  fireEvent.click(screen.getByRole("button", { name: "Dataset Finder" }));
  expect(turns()).toBe(`${finder}|agent:${RECORDED}`);
  await settle();
  expect(readsOf("a2")).toBe(2);
});

test("this tab's ask that the server refused before it kept anything stays in the chat across a read, until the chat is cleared", async () => {
  const socket = await anasTabInTheRoom();
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ana's ask is refused before its turn is built: the server keeps nothing
  // of it, and her tab says why under her message.
  api.askTurn.mockRejectedValueOnce(refused(429, "Too many asks of this agent at once."));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  });
  const failed = `${before}|user:Build it.|agent:(error) Too many asks of this agent at once.`;
  await waitFor(() => expect(turns()).toBe(failed));

  // A Solve's turn lands in the chat, which is read again: her message and
  // its error stay where they were, with the new turn after them.
  server.a1.turns.push(said("agent", SOLVED));
  chatChanged(socket, "a1");
  await waitFor(() => expect(turns()).toBe(`${failed}|agent:${SOLVED}`));
  await settle();
  expect(turns()).toBe(`${failed}|agent:${SOLVED}`);

  // Cleared, the chat holds none of it, on the server or in her tab.
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Clear the Dataflow Builder's chat" }));
  });
  server.a1 = { turns: [], asks: [] };
  chatChanged(socket, "a1");
  await settle();
  expect(turns()).toBe("");
});

test("a message this tab sends while the server writes into its chat stays, and says why when its ask is refused", async () => {
  const socket = await anasTabInTheRoom();
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ana sends a message; the server has not answered her ask yet.
  let refuse: (e: unknown) => void = () => undefined;
  api.askTurn.mockImplementationOnce(() => new Promise((_resolve, reject) => (refuse = reject)) as never);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  });
  expect(turns()).toBe(`${before}|user:Build it.`);

  // Meanwhile a Solve's turn lands in the chat, which is read again: the
  // server holds no ask of hers yet, and her message stays, after the turn.
  server.a1.turns.push(said("agent", SOLVED));
  chatChanged(socket, "a1");
  await waitFor(() => expect(readsOf("a1")).toBe(2));
  await settle();
  expect(turns()).toBe(`${before}|agent:${SOLVED}|user:Build it.`);
  expect(screen.getByTestId("run-status").textContent).toBe("running");

  // The server refuses her ask: the chat says why, under her message.
  await act(async () => {
    refuse(refused(409, "This agent is busy with another ask."));
  });
  await settle();
  expect(turns()).toBe(`${before}|agent:${SOLVED}|user:Build it.|agent:(error) This agent is busy with another ask.`);
  expect(screen.getByTestId("run-status").textContent).toBe("error");
});

/** Each card action, as the Node Builder's chat offers it: the button that
 * starts it, the label it shows while at work, the server's request, its
 * answer, and the status and outcome the card holds after it. */
const CARD_ACTIONS = [
  {
    action: "Undo",
    card: changeCard,
    id: "c1",
    request: () => api.undoChange,
    answer: { attachmentId: "a3", changeId: "c1", status: "undone", canvas: [] },
    status: "undone",
    outcome: "Undone",
  },
  {
    action: "Apply",
    card: reviewCard,
    id: "p1",
    request: () => api.applyProposal,
    answer: {},
    status: "applied",
    outcome: "Applied",
  },
  {
    action: "Dismiss",
    card: reviewCard,
    id: "p1",
    request: () => api.dismissProposal,
    answer: undefined,
    status: "dismissed",
    outcome: "Dismissed",
  },
];

/** The card's buttons that act on it: Undo, Apply, Dismiss, as they read idle or at work. */
const actionButtons = (card: HTMLElement) =>
  within(card).queryAllByRole("button", { name: /^(Undo|Undoing…|Apply|Applying…|Dismiss)$/ });

test.each(CARD_ACTIONS)(
  "a card's $action keeps it at work until the chat is read after it, the read the room's word started meanwhile included",
  async ({ action, card, id, request, answer, status, outcome }) => {
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, FINDER, NODE_BUILDER] } as never);
    const socket = await anasTabInTheRoom(<Panel />);
    await opens("Node Builder", "a3", `user:${REWRITE}|agent:${REWRITTEN}`);

    let answered: (value: unknown) => void = () => undefined;
    (request() as jest.Mock).mockImplementationOnce(() => new Promise((resolve) => (answered = resolve)));
    await act(async () => {
      fireEvent.click(within(card()).getByRole("button", { name: action }));
    });

    // The server sets the card's status and tells the room before it
    // answers: the word starts a read of the chat, slow to land.
    const read = holdNextRead("a3");
    setStatus("a3", id, status);
    chatChanged(socket, "a3");
    await act(async () => {
      answered(answer);
    });
    await settle();

    // The action answered, but the chat is not read after it yet: the card
    // offers no action on the status it held before.
    const buttons = actionButtons(card());
    expect(buttons.length).toBeGreaterThan(0);
    for (const button of buttons) expect(button).toBeDisabled();

    // The read lands: the card says the action's outcome, with no action left
    // and nothing refused.
    await read.letGo();
    await waitFor(() => expect(within(card()).getByText(outcome)).toBeInTheDocument());
    expect(actionButtons(card())).toHaveLength(0);
    expect(screen.queryByRole("alert")).toBeNull();
  },
);

test("a refused Undo says why on its card, across reads of the chat and a look at another chat, until Ana acts on the card again", async () => {
  api.listAttachments.mockResolvedValue({ attachments: [BUILDER, FINDER, NODE_BUILDER] } as never);
  const socket = await anasTabInTheRoom(<Panel />);
  const nodeBuilder = `user:${REWRITE}|agent:${REWRITTEN}`;
  await opens("Node Builder", "a3", nodeBuilder);

  // The dev check's refusal: nothing was undone, so the change stands.
  const why = "Someone changed this dataflow after; nothing was undone.";
  api.undoChange.mockRejectedValueOnce(refused(409, why));
  await act(async () => {
    fireEvent.click(within(changeCard()).getByRole("button", { name: "Undo" }));
  });
  await waitFor(() => expect(within(changeCard()).getByRole("alert")).toHaveTextContent(why));
  expect(within(changeCard()).getByRole("button", { name: "Undo" })).toBeEnabled();

  // Another tab writes into the chat, which is read again: the card still
  // says why.
  const drawn = "The sum's chart is drawn.";
  server.a3.turns.push(said("agent", drawn));
  chatChanged(socket, "a3");
  await waitFor(() => expect(turns()).toBe(`${nodeBuilder}|agent:${drawn}`));
  expect(within(changeCard()).getByRole("alert")).toHaveTextContent(why);

  // Ana looks at the Builder's chat, then comes back: the card still says why.
  await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);
  await opens("Node Builder", "a3", `${nodeBuilder}|agent:${drawn}`);
  expect(within(changeCard()).getByRole("alert")).toHaveTextContent(why);

  // She acts on the card again: the reason goes, and the Undo's own outcome
  // shows.
  let answered: (value: unknown) => void = () => undefined;
  api.undoChange.mockImplementationOnce(() => new Promise((resolve) => (answered = resolve)) as never);
  await act(async () => {
    fireEvent.click(within(changeCard()).getByRole("button", { name: "Undo" }));
  });
  expect(within(changeCard()).queryByRole("alert")).toBeNull();
  setStatus("a3", "c1", "undone");
  await act(async () => {
    answered({ attachmentId: "a3", changeId: "c1", status: "undone", canvas: [] });
  });
  await waitFor(() => expect(within(changeCard()).getByText("Undone")).toBeInTheDocument());
  expect(within(changeCard()).queryByRole("alert")).toBeNull();
});

test.each([
  {
    action: "Apply",
    request: () => api.applyProposal,
    why: "The dataset is not in the Data Catalog any more.",
    status: "stale",
  },
  { action: "Dismiss", request: () => api.dismissProposal, why: "This install was reviewed already.", status: null },
])("a refused $action says why on its card, as an alert, across a look at another chat", async ({ action, request, why, status }) => {
  api.listAttachments.mockResolvedValue({ attachments: [BUILDER, FINDER, NODE_BUILDER] } as never);
  await anasTabInTheRoom(<Panel />);
  const nodeBuilder = `user:${REWRITE}|agent:${REWRITTEN}`;
  await opens("Node Builder", "a3", nodeBuilder);

  (request() as jest.Mock).mockImplementationOnce(async () => {
    if (status) setStatus("a3", "p1", status);
    throw refused(409, why);
  });
  await act(async () => {
    fireEvent.click(within(reviewCard()).getByRole("button", { name: action }));
  });
  await waitFor(() => expect(within(reviewCard()).getByRole("alert")).toHaveTextContent(why));

  await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);
  await opens("Node Builder", "a3", nodeBuilder);
  expect(within(reviewCard()).getByRole("alert")).toHaveTextContent(why);
});

test.each([
  {
    action: "Undo",
    card: changeCard,
    id: "c1",
    request: () => api.undoChange,
    why: "Someone changed this dataflow after; nothing was undone.",
    status: 409,
    resolved: "undone",
    outcome: "Undone",
  },
  {
    action: "Apply",
    card: reviewCard,
    id: "p1",
    request: () => api.applyProposal,
    why: "The Data Catalog did not answer; nothing was installed.",
    status: 502,
    resolved: "applied",
    outcome: "Applied",
  },
])(
  "a refused $action says why no more once someone else's $action moves its card on, in the open chat and drawn anew",
  async ({ action, card, id, request, why, status, resolved, outcome }) => {
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, FINDER, NODE_BUILDER] } as never);
    const socket = await anasTabInTheRoom(<Panel />);
    const nodeBuilder = `user:${REWRITE}|agent:${REWRITTEN}`;
    await opens("Node Builder", "a3", nodeBuilder);

    // Ana's action is refused: her card says why.
    (request() as jest.Mock).mockRejectedValueOnce(refused(status, why));
    await act(async () => {
      fireEvent.click(within(card()).getByRole("button", { name: action }));
    });
    await waitFor(() => expect(within(card()).getByRole("alert")).toHaveTextContent(why));

    // Ben's own action in his tab moves the card on. The room tells Ana's
    // tab, which reads the chat: her card says its outcome, and no longer why
    // her own action was refused, though she never acted on it again.
    setStatus("a3", id, resolved);
    chatChanged(socket, "a3");
    await waitFor(() => expect(within(card()).getByText(outcome)).toBeInTheDocument());
    expect(within(card()).queryByRole("alert")).toBeNull();

    // Drawn anew, after a look at another chat, it says no reason either.
    await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);
    await opens("Node Builder", "a3", nodeBuilder);
    expect(within(card()).getByText(outcome)).toBeInTheDocument();
    expect(within(card()).queryByRole("alert")).toBeNull();
  },
);

describe("the fixes of a network of lines, each with an Undo of its own on one card", () => {
  const FIX = "Fix them, and leave what is real.";
  const FIXED = "I fixed 7 places in the sidewalks, and left 3 lines as they are.";
  const chat = `user:${FIX}|agent:${FIXED}`;

  /** The server's chat holds the card of the fixes as *card*. */
  const serverHolds = (card: FixesCard) => {
    server.a4.turns = server.a4.turns.map((turn) => (turn.content ? { ...turn, content: [card] } : turn));
  };
  /** The server answers the next Undo with *answer*, its chat holding *card* by then. */
  const undoAnswers = (card: FixesCard, answer: unknown) =>
    api.undoChange.mockImplementationOnce(async () => {
      serverHolds(card);
      return answer as never;
    });
  const fixesCard = () => screen.getByRole("group", { name: `Change: ${SEVEN_FIXES.summary}` });
  const titleOf = (n: number) => SEVEN_FIXES.network.fixes.find((fix) => fix.n === n)!.title;
  const rowOf = (n: number) => within(fixesCard()).getByText(titleOf(n)).closest("li")!;
  const undoOf = (n: number) => within(rowOf(n)).getByRole("button", { name: `Undo: ${titleOf(n)}` });
  const clicks = (button: HTMLElement) =>
    act(async () => {
      fireEvent.click(button);
    });
  /** The card gives one reason, *why*, under the row of fix *n*. */
  const saysWhyUnder = (n: number, why: string) => {
    expect(within(rowOf(n)).getByRole("alert")).toHaveTextContent(why);
    expect(within(fixesCard()).getAllByRole("alert")).toHaveLength(1);
  };

  beforeEach(() => {
    server.a4 = {
      turns: [said("user", FIX), { role: "agent", text: FIXED, content: [SEVEN_FIXES] }],
      asks: [],
    };
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, NETWORK_FIXER] } as never);
  });

  test("one is undone by its number, and its row says so once the chat is read after it, the others as they were", async () => {
    await anasTabInTheRoom(<Panel />);
    await opens("Network Fixer", "a4", chat);

    undoAnswers(cardAfter(UNDO_ONE), answerTo(UNDO_ONE));
    await clicks(undoOf(5));
    expect(api.undoChange.mock.calls).toEqual([["p1", "a4", "change-1", false, 5]]);
    await waitFor(() => expect(within(rowOf(5)).getByText("Undone")).toBeInTheDocument());
    expect(within(fixesCard()).getAllByText("Undone")).toHaveLength(1);
    expect(within(fixesCard()).getByRole("button", { name: "Undo all 6" })).toBeEnabled();
    expect(within(fixesCard()).getByText("10 edits in its list, each labelled Network Fixer.")).toBeInTheDocument();
    expect(within(fixesCard()).queryByRole("alert")).toBeNull();
  });

  test("a refused Undo of one says why under its row, across the Undo of another, a new read of the chat and a look at another chat, until Ana asks for it again", async () => {
    const socket = await anasTabInTheRoom(<Panel />);
    await opens("Network Fixer", "a4", chat);
    const why = UNDO_REFUSED.refused!.message;
    api.undoChange.mockRejectedValueOnce(refused(UNDO_REFUSED.refused!.status, why));
    await clicks(undoOf(2));
    await waitFor(() => saysWhyUnder(2, why));
    expect(undoOf(2)).toBeEnabled();

    // Another fix goes: the card is as applied as it was, and says why still.
    undoAnswers(cardAfter(UNDO_ONE), answerTo(UNDO_ONE));
    await clicks(undoOf(5));
    await waitFor(() => expect(within(rowOf(5)).getByText("Undone")).toBeInTheDocument());
    saysWhyUnder(2, why);

    // Another tab writes into the chat, which is read again.
    const checked = "The network has 3 problems left.";
    server.a4.turns.push(said("agent", checked));
    chatChanged(socket, "a4");
    await waitFor(() => expect(turns()).toBe(`${chat}|agent:${checked}`));
    saysWhyUnder(2, why);

    // Ana looks at the Builder's chat, then comes back.
    await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);
    await opens("Network Fixer", "a4", `${chat}|agent:${checked}`);
    saysWhyUnder(2, why);

    // Nothing builds on it now: asked for again, it goes, and its reason with it.
    const without = cardWithout(cardAfter(UNDO_ONE), [2], 6);
    undoAnswers(without, { ...answerTo(UNDO_ONE), network: without.network });
    await clicks(undoOf(2));
    await waitFor(() => expect(within(rowOf(2)).getByText("Undone")).toBeInTheDocument());
    expect(within(fixesCard()).queryByRole("alert")).toBeNull();
    expect(within(fixesCard()).getByRole("button", { name: "Undo all 5" })).toBeEnabled();
  });

  test("an Undo of all that left one says why under its row, across a new read of the chat and a look at another, until someone else undoes it", async () => {
    const socket = await anasTabInTheRoom(<Panel />);
    await opens("Network Fixer", "a4", chat);
    const [{ n, message }] = UNDO_ALL_BUT_ONE.kept!;
    undoAnswers(cardAfter(UNDO_ALL_BUT_ONE), WHOLE_ANSWER);
    await clicks(within(fixesCard()).getByRole("button", { name: "Undo all 7" }));
    expect(api.undoChange.mock.calls).toEqual([["p1", "a4", "change-1"]]);
    await waitFor(() => expect(within(fixesCard()).getAllByText("Undone")).toHaveLength(6));
    saysWhyUnder(n, message);
    // One fix is left, whose own row is enough.
    expect(within(fixesCard()).getAllByRole("button")).toEqual([undoOf(n)]);

    const checked = "The network has 5 problems left.";
    server.a4.turns.push(said("agent", checked));
    chatChanged(socket, "a4");
    await waitFor(() => expect(turns()).toBe(`${chat}|agent:${checked}`));
    saysWhyUnder(n, message);
    await opens("Dataflow Builder", "a1", `user:${ASKED}|agent:${PAUSED}`);
    await opens("Network Fixer", "a4", `${chat}|agent:${checked}`);
    saysWhyUnder(n, message);

    // Ben takes the later edit out and undoes the fix in his tab: the card
    // ends, though Ana never asked again.
    serverHolds(cardAfter(UNDO_ALL));
    chatChanged(socket, "a4");
    await waitFor(() => expect(within(fixesCard()).queryByRole("button")).toBeNull());
    expect(within(fixesCard()).queryByRole("alert")).toBeNull();
    expect(within(fixesCard()).queryByText(/in its list/)).toBeNull();
  });
});

test("this tab's refused ask goes when another tab clears the chat, and its next refused ask stays across a read", async () => {
  const socket = await anasTabInTheRoom();
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ana's ask is refused before the server keeps anything of it.
  const tooMany = "Too many asks of this agent at once.";
  api.askTurn.mockRejectedValueOnce(refused(429, tooMany));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  });
  const failed = `user:Build it.|agent:(error) ${tooMany}`;
  await waitFor(() => expect(turns()).toBe(`${before}|${failed}`));

  // Ben clears the Builder's chat in his tab. Ana's tab, told, reads it
  // again: the read says the chat was cleared since her last read, and her
  // refused ask goes with the rest, as her own Clear would take it.
  server.a1 = { turns: [], asks: [], clears: 1 };
  chatChanged(socket, "a1");
  await waitFor(() => expect(readsOf("a1")).toBe(2));
  await settle();
  expect(turns()).toBe("");
  expect(screen.getByTestId("run-status").textContent).toBe("none");

  // Her next ask is refused too, after the clear: it stays across the next
  // read, which finds the chat cleared no more since.
  api.askTurn.mockRejectedValueOnce(refused(429, tooMany));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  });
  await waitFor(() => expect(turns()).toBe(failed));
  server.a1.turns.push(said("agent", SOLVED));
  chatChanged(socket, "a1");
  await waitFor(() => expect(readsOf("a1")).toBe(3));
  await settle();
  expect(turns()).toBe(`${failed}|agent:${SOLVED}`);
});

test("a reply that streams in after this tab's refused ask grows in its own turn, never as the error, and shows once", async () => {
  const socket = await anasTabInTheRoom();
  const before = `user:${ASKED}|agent:${PAUSED}`;
  await opens("Dataflow Builder", "a1", before);

  // Ben asks the Builder in his tab, and his turn streams into Ana's.
  const bens = "b".repeat(32);
  turnEvent(socket, bens, 0, "asked", { by: BEN, message: "Map the branches.", askedAt: 1, waiting: false });
  turnEvent(socket, bens, 1, "started", { startedAt: 2 });
  turnEvent(socket, bens, 2, "execution", { executionId: "e7" });
  turnEvent(socket, bens, 3, "delta", { text: "Mapping" });
  expect(turns()).toBe(`${before}|user:Map the branches.|agent:Mapping`);

  // Ana asks too, and the server refuses her ask before it keeps anything.
  const tooMany = "Too many asks of this agent at once.";
  api.askTurn.mockRejectedValueOnce(refused(429, tooMany));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  });
  const hers = `user:Build it.|agent:(error) ${tooMany}`;
  await waitFor(() => expect(turns()).toBe(`${before}|user:Map the branches.|agent:Mapping|${hers}`));

  // Ben's reply goes on: it grows in its own turn, and her error stays hers.
  turnEvent(socket, bens, 4, "delta", { text: " the branches." });
  expect(turns()).toBe(`${before}|user:Map the branches.|agent:Mapping the branches.|${hers}`);
  expect(errors()).toBe(`(error) ${tooMany}`);

  // His turn ends, and the server holds its exchange. Read again, the chat
  // shows his reply once, as a reply, and her refused ask after it.
  server.a1 = {
    turns: [
      ...server.a1.turns,
      { role: "user", text: "Map the branches.", by: BEN },
      {
        role: "agent",
        text: "Mapping the branches.",
        execution: { executionId: "e7", usage: null, status: "ok", durationMs: 5 },
      },
      said("agent", SOLVED),
    ],
    asks: [],
  };
  turnEvent(socket, bens, 5, "done", { reply: "Mapping the branches.", executionId: "e7", usage: null });
  chatChanged(socket, "a1");
  const after = `${before}|user:Map the branches.|agent:Mapping the branches.|${hers}|agent:${SOLVED}`;
  await waitFor(() => expect(turns()).toBe(after));
  await settle();
  expect(turns()).toBe(after);
  expect(errors()).toBe(`(error) ${tooMany}`);
});

test.each([
  { when: "before them", toldFirst: true },
  { when: "only after them", toldFirst: false },
])(
  "this tab's ask that the server took though neither of its two requests was answered shows once, with no error, the room telling it $when",
  async ({ toldFirst }) => {
    const socket = await anasTabInTheRoom();
    const before = `user:${ASKED}|agent:${PAUSED}`;
    await opens("Dataflow Builder", "a1", before);

    // Ana asks. The server takes her ask, but neither her request nor the
    // one that asks again by its id gets an answer.
    const lost = () => new TypeError("Failed to fetch");
    let lose: (e: unknown) => void = () => undefined;
    api.askTurn
      .mockImplementationOnce(() => new Promise((_resolve, reject) => (lose = reject)) as never)
      .mockRejectedValueOnce(lost());
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    });
    const askId = api.askTurn.mock.calls[0][2];
    const itStarts = () => {
      turnEvent(socket, askId, 0, "asked", { by: ANA, message: "Build it.", askedAt: 1, waiting: false });
      turnEvent(socket, askId, 1, "started", { startedAt: 2 });
    };
    if (toldFirst) itStarts();
    await act(async () => {
      lose(lost());
    });
    await settle();
    expect(api.askTurn).toHaveBeenCalledTimes(2);
    if (!toldFirst) itStarts();

    // Her ask runs on the server: the chat shows her message once, no error.
    expect(turns()).toBe(`${before}|user:Build it.`);
    expect(errors()).toBe("");
    expect(screen.getByTestId("run-status").textContent).toBe("running");

    // Its reply streams, its turn ends, and the server holds the exchange:
    // read again, the chat shows it once.
    turnEvent(socket, askId, 2, "execution", { executionId: "e9" });
    turnEvent(socket, askId, 3, "delta", { text: "Building the map." });
    server.a1 = {
      turns: [
        ...server.a1.turns,
        { role: "user", text: "Build it.", by: ANA },
        {
          role: "agent",
          text: "Building the map.",
          execution: { executionId: "e9", usage: null, status: "ok", durationMs: 5 },
        },
        said("agent", RECORDED),
      ],
      asks: [],
    };
    turnEvent(socket, askId, 4, "done", { reply: "Building the map.", executionId: "e9", usage: null });
    chatChanged(socket, "a1");
    const after = `${before}|user:Build it.|agent:Building the map.|agent:${RECORDED}`;
    await waitFor(() => expect(turns()).toBe(after));
    await settle();
    expect(turns()).toBe(after);
    expect(errors()).toBe("");
  },
);
