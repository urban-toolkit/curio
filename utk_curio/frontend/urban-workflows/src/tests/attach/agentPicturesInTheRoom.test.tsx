/**
 * A turn's view.picture asks the asker's tab for a picture of a chart or a
 * map (`picture_asked`, turn_jobs.py). Every tab of the account that asked
 * hears it through the room and answers, whether or not it shows the chat
 * that asked; no tab of another account's answers. A tab out of the room,
 * which follows its own ask by its stream, answers the picture its stream
 * brings. The event draws nothing in the chat, and the ask's later events
 * follow it in order.
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ projectId: "p1", viewerMode: "owner" }),
}));

// The room this tab joined, and each handler of its events.
const mockRoom = new Map<string, Set<(payload: unknown) => void>>();
const mockCollab = {
  connected: true,
  participantId: "tab-1" as string | null,
  role: "owner" as string | null,
  users: [],
  lockedNodes: {},
  activity: [],
  lockNode: () => undefined,
  unlockNode: () => undefined,
  onRemote: (event: string, handler: (payload: unknown) => void) => {
    if (!mockRoom.has(event)) mockRoom.set(event, new Set());
    mockRoom.get(event)?.add(handler);
    return () => {
      mockRoom.get(event)?.delete(handler);
    };
  },
};
jest.mock("../../providers/CollaborationProvider", () => ({ useCollab: () => mockCollab }));

// This tab is Ana's, account 9.
const mockViewer = { user: { id: 9, username: "ana", name: "Ana" } };
jest.mock("../../providers/userContext", () => ({
  ...jest.requireActual("../../providers/userContext"),
  useUserContext: () => mockViewer,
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
    answerPicture: jest.fn(),
    readPicture: jest.fn(),
  },
}));

import { agentsApi } from "../../services/agents";
import { AgentAttachmentsProvider, useAgentAttachmentsContext } from "../../providers/agents";
import { forgetPictureAnswers } from "../../providers/agents/pictureAnswers";
import { registerBehavior } from "../../registry/behaviorRegistry";
import type { NodeBehaviorHook } from "../../registry/types";
import { pictureOfTheMountedView, providePicture } from "../../utils/viewPictures";

const api = agentsApi as jest.Mocked<typeof agentsApi>;

// The chart's behavior draws its picture as the built-in Vega-Lite one
// registers it (registry/builtinBehaviors): by the drawer its view hands over.
registerBehavior("vega", (() => ({})) as unknown as NodeBehaviorHook, { picture: pictureOfTheMountedView });

const ANA = { account: "9", name: "Ana" };
const BOB = { account: "7", name: "Bob" };
const PNG = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });

const attachment = {
  attachmentId: "a1",
  coord: "agent.test.chart-looker@1",
  target: { kind: "node" as const, targetId: "chart" },
  sessionId: "s1",
  revision: 1,
  name: "Chart Looker",
  category: "node",
  hooks: ["node"],
  intent: "prompt text",
  intentEdited: false,
  title: "Titled",
  titleEdited: true,
};

const Harness: React.FC = () => {
  const ctx = useAgentAttachmentsContext();
  if (!ctx) return null;
  const turns = ctx.transcripts["a1"] ?? [];
  return (
    <div>
      <button onClick={() => ctx.openChat("a1")}>open</button>
      <button onClick={() => void ctx.sendMessage("a1", "Look at the chart.")}>send</button>
      <div data-testid="turns">{turns.map((t) => `${t.role}:${t.text}`).join("|")}</div>
      <div data-testid="lines">{(ctx.toolActivity["a1"] ?? []).join("|")}</div>
    </div>
  );
};

function renderHarness() {
  return render(
    <AgentAttachmentsProvider>
      <Harness />
    </AgentAttachmentsProvider>,
  );
}

/** The room tells this tab one event of an ask on the dataflow's attachment. */
function tell(envelope: { askId: string; seq: number; event: string; data: Record<string, unknown> }) {
  act(() => {
    for (const handler of Array.from(mockRoom.get("agent_turn") ?? [])) {
      handler({ projectId: "p1", attachmentId: "a1", ...envelope });
    }
  });
}

/** A turn's ask for a picture of the chart, by *who*. */
const pictureAsked = (requestId: string, who: { account: string; name: string }) => ({
  requestId, nodeId: "chart", view: null, behavior: "vega", askedBy: who,
});

/** Let what the tab started settle. */
const settle = () => act(async () => {
  await new Promise((resolve) => setTimeout(resolve, 0));
});

let takeBack: () => void = () => undefined;
let drawer: jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  mockRoom.clear();
  mockCollab.role = "owner";
  mockCollab.participantId = "tab-1";
  forgetPictureAnswers();
  drawer = jest.fn(async () => ({ png: PNG, width: 150, height: 110 }));
  takeBack = providePicture("chart", drawer);
  api.listAttachments.mockResolvedValue({ attachments: [attachment] } as never);
  api.getSession.mockResolvedValue({
    attachmentId: "a1", sessionId: "s1", turns: [{ role: "user", text: "earlier" }], asks: [],
  });
  api.askTurn.mockImplementation(async (_p, attachmentId, askId) => ({ askId, attachmentId, state: "running" }));
  api.answerPicture.mockResolvedValue({ askId: "k1", requestId: "r1", answered: true });
});

afterEach(() => takeBack());

describe("a picture a turn asks of the asker's tabs", () => {
  it("every tab of the account that asked draws the chart and sends its picture, though it shows no chat", async () => {
    renderHarness();
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    tell({ askId: "k1", seq: 2, event: "picture_asked", data: pictureAsked("r1", ANA) });
    await waitFor(() => expect(api.answerPicture).toHaveBeenCalledWith("p1", "a1", "k1", "r1", PNG));
    expect(drawer).toHaveBeenCalledWith(null);
    expect(api.getSession).not.toHaveBeenCalled();
  });

  it("no tab of another account's answers a picture asked for", async () => {
    renderHarness();
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    tell({ askId: "k1", seq: 2, event: "picture_asked", data: pictureAsked("r1", BOB) });
    await settle();
    expect(drawer).not.toHaveBeenCalled();
    expect(api.answerPicture).not.toHaveBeenCalled();
  });

  it("in the chat that shows the ask, the picture draws nothing, and the ask's next event follows it", async () => {
    renderHarness();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("user:earlier"));
    tell({ askId: "k1", seq: 0, event: "asked", data: { by: { kind: "person", ...ANA }, message: "Look at it.", askedAt: 1, waiting: false } });
    tell({ askId: "k1", seq: 1, event: "started", data: { startedAt: 2 } });
    tell({ askId: "k1", seq: 2, event: "picture_asked", data: pictureAsked("r1", ANA) });
    tell({ askId: "k1", seq: 3, event: "delta", data: { text: "The tallest bar is at 8 am." } });
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("user:earlier|user:Look at it.|agent:The tallest bar is at 8 am."),
    );
    await waitFor(() => expect(api.answerPicture).toHaveBeenCalledTimes(1));
    await settle();
    expect(screen.getByTestId("lines").textContent).toBe("");
    // Read once, when it opened: no event was skipped.
    expect(api.getSession).toHaveBeenCalledTimes(1);
  });

  it("a tab out of the room answers the picture its own ask's stream brings", async () => {
    mockCollab.role = null;
    mockCollab.participantId = null;
    let streamed: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    api.runAttachmentStream.mockImplementation((_p, _a, _m, _onDelta, onEvent) => {
      streamed = (name, payload) => onEvent?.(name, payload);
      return new Promise(() => undefined);
    });
    renderHarness();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("user:earlier"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() => expect(api.runAttachmentStream).toHaveBeenCalled());
    act(() => streamed("picture_asked", pictureAsked("r2", ANA)));
    const askId = api.runAttachmentStream.mock.calls[0][6];
    await waitFor(() => expect(api.answerPicture).toHaveBeenCalledWith("p1", "a1", askId, "r2", PNG));
    expect(askId).toEqual(expect.any(String));
  });
});
