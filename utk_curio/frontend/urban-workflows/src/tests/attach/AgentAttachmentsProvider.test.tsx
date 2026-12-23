import React from "react";
import { render, screen, fireEvent, waitFor, act, within } from "@testing-library/react";

// What this tab tells the others it removed (`presence.noteRemoval`). The
// canvas's nodes are plan A's (`mockFlowNodes`, below), which the plan line
// names its nodes by.
const mockNoteRemoval = jest.fn();
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: "p1",
    nodes: mockFlowNodes,
    dataflowDoc: { noteRemoval: (ids: string[]) => mockNoteRemoval(ids) },
  }),
}));

const mockPaletteRefresh = jest.fn();
jest.mock("../../services/agents/agentEvents", () => ({
  ...jest.requireActual("../../services/agents/agentEvents"),
  notifyAgentCatalogRefresh: () => mockPaletteRefresh(),
}));

// The chat panel the line tests render loads the package review on demand
// only; mocked so this suite stays network-free, as the panel's own suite is.
jest.mock("../../services/packages/packagesApi", () => ({ packagesApi: {} }));

jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: {
    listAttachments: jest.fn(),
    attach: jest.fn(),
    detachAttachment: jest.fn(),
    runAttachment: jest.fn(),
    runAttachmentStream: jest.fn(),
    askTurn: jest.fn(),
    followTurn: jest.fn(),
    stopTurn: jest.fn(),
    withdrawTurn: jest.fn(),
    updateAttachmentIntent: jest.fn(),
    updateAttachmentTitle: jest.fn(),
    getSession: jest.fn(),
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
    recordDatasetSelection: jest.fn(),
  },
}));

/** A follow of an ask (`followTurn`) that says *envelopes*, the ask's id
 * and attachment filled in from the call. */
function followed(...envelopes: Array<{ seq: number; event: string; data: Record<string, unknown> }>) {
  return async (
    pid: string,
    attachmentId: string,
    askId: string,
    onEnvelope: (envelope: { projectId: string; attachmentId: string; askId: string; seq: number; event: string; data: Record<string, unknown> }) => void,
  ) => {
    for (const envelope of envelopes) onEnvelope({ projectId: pid, attachmentId, askId, ...envelope });
  };
}

/** The ask as a follow's first envelope says it: running, with its turn's
 * execution so far. */
function runningView(executionId: string) {
  return {
    seq: 2,
    event: "snapshot",
    data: {
      askId: "x", by: null, message: "hi", state: "running", askedAt: 1, startedAt: 1, seq: 2, text: "",
      events: [{ seq: 2, event: "execution", data: { executionId } }],
    },
  };
}

import { MemoryRouter } from "react-router-dom";

import { agentsApi } from "../../services/agents";
import type { AgentApplyResult, AgentSessionTurn } from "../../services/agents";
import { solveNodeHoldFor } from "../../services/agents/planBuild";
import { DATASET_CATALOG_REFRESH_EVENT } from "../../services/datasetCatalog/datasetCatalogApi";
import {
  AgentAttachmentsProvider,
  useAgentAttachmentsContext,
} from "../../providers/agents";
import { AgentChatPanel } from "../../components/agents/attach/AgentChatPanel";
import { AT_WORK_RUNS } from "../../components/agents/attach/builderStrip/builderStripDerived";
import { upstreamGraphOf } from "../../components/agents/attach/upstreamGraph";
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

const attachment = {
  attachmentId: "a1",
  coord: "agent.test.my-explainer@1",
  target: { kind: "canvas" as const },
  sessionId: "s1",
  revision: 1,
  name: "My Explainer",
  category: "node",
  hooks: ["node"],
  intent: "prompt text",
  intentEdited: false,
  title: null,
  titleEdited: false,
};

/** Minimal consumer: exposes open/close/send/detach/clear and prints the state. */
const Harness: React.FC = () => {
  const ctx = useAgentAttachmentsContext();
  if (!ctx) return null;
  const turns = ctx.transcripts["a1"] ?? [];
  return (
    <div>
      <button onClick={() => ctx.openChat("a1")}>open</button>
      <button onClick={() => ctx.closeChat()}>close</button>
      <button onClick={() => void ctx.sendMessage("a1", "hi")}>send</button>
      <button onClick={() => void ctx.sendMessage("a1", "hi", "LIVE-TRILL")}>send-ctx</button>
      <button onClick={() => void ctx.detach("a1")}>detach</button>
      <button onClick={() => void ctx.clearConversation("a1")}>clear</button>
      <button onClick={() => void ctx.saveTitle("a1", "New Name")}>rename</button>
      <button onClick={() => void ctx.applyProposal("a1", "p1").catch(() => undefined)}>
        apply
      </button>
      <button onClick={() => void ctx.solveAttachment("a1").catch(() => undefined)}>solve</button>
      <button onClick={() => void ctx.undoChange("a1", "c1").catch(() => undefined)}>undo-change</button>
      <button onClick={() => void ctx.undoChange("a1", "c1", true).catch(() => undefined)}>undo-change-anyway</button>
      {[2, 5].map((n) => (
        <button key={n} onClick={() => void ctx.undoChange("a1", SEVEN_FIXES.changeId, false, n).catch(() => undefined)}>
          {`undo-fix-${n}`}
        </button>
      ))}
      <button onClick={() => void ctx.undoChange("a1", SEVEN_FIXES.changeId).catch(() => undefined)}>undo-fixes</button>
      <div data-testid="refusals">{JSON.stringify(ctx.refusals["a1"] ?? {})}</div>
      <button onClick={() => void ctx.validateNode("a1", { ref: "ra" }).catch(() => undefined)}>
        validate-node
      </button>
      <button onClick={() => void ctx.runSimulation("a1", "auto").catch(() => undefined)}>
        run-simulation
      </button>
      <button onClick={() => void ctx.cancelSolve("a1")}>cancel-solve</button>
      <button onClick={() => void ctx.solveNode("a1", "n1").catch(() => undefined)}>solve-node</button>
      <div data-testid="solve-node-activity">{ctx.solveNodeActivity["a1"] ?? "∅"}</div>
      <div data-testid="simulation-activity">{ctx.simulationActivity["a1"] ?? "∅"}</div>
      <div data-testid="solve-progress">
        {Object.entries(ctx.solveProgress["a1"] ?? {})
          .map(([n, st]) => `${n}:${st}`)
          .join("|") || "∅"}
      </div>
      <div data-testid="solve-errors">
        {Object.entries(ctx.solveErrors["a1"] ?? {})
          .map(([n, e]) => `${n}:${e}`)
          .join("|") || "∅"}
      </div>
      <div data-testid="solve-wave">
        {ctx.solveWave["a1"] ? `${ctx.solveWave["a1"].wave}/${ctx.solveWave["a1"].of}:${ctx.solveWave["a1"].nodeIds.join(",")}` : "∅"}
      </div>
      <div data-testid="solve-notices">
        {Object.entries(ctx.solveNotices["a1"] ?? {})
          .map(([n, e]) => `${n}:${e}`)
          .join("|") || "∅"}
      </div>
      <div data-testid="solve-waiting">
        {(ctx.solveWaiting["a1"] ?? [])
          .map((w) => `${w.nodeId}:${w.kind}`)
          .join("|") || "∅"}
      </div>
      <div data-testid="solve-remedies">
        {Object.entries(ctx.solveRemedies["a1"] ?? {})
          .map(([n, remedy]) => `${n}:${remedy.kind}`)
          .join("|") || "∅"}
      </div>
      <div data-testid="selected">{ctx.selectedId ?? "none"}</div>
      <div data-testid="hydrating">{ctx.hydratingId ?? "none"}</div>
      <div data-testid="turns">{turns.map((t) => `${t.role}:${t.text}`).join("|")}</div>
      <div data-testid="executions">
        {turns
          .map((t) =>
            t.execution
              ? `${t.execution.executionId}:${t.execution.usage?.inputTokens ?? "∅"}/${t.execution.usage?.outputTokens ?? "∅"}`
              : "∅",
          )
          .join("|")}
      </div>
      <div data-testid="contents">
        {turns
          .map((t) => (t.content?.length ? t.content.map((p) => p.type).join(",") : "∅"))
          .join("|")}
      </div>
      <div data-testid="titles">{ctx.attachments.map((a) => a.title ?? "∅").join(",")}</div>
      <div data-testid="run-status">
        {(() => {
          // dev/80: phase : durationMs? : final usage : interim liveUsage
          const rs = ctx.runStatus["a1"];
          if (!rs) return "∅";
          const usage = rs.usage
            ? `${rs.usage.inputTokens}/${rs.usage.outputTokens}`
            : "∅";
          const live = rs.liveUsage
            ? `${rs.liveUsage.inputTokens}/${rs.liveUsage.outputTokens}`
            : "∅";
          return `${rs.phase}:${typeof rs.durationMs === "number" ? "ms" : "∅"}:${usage}:${live}`;
        })()}
      </div>
    </div>
  );
};

function renderProvider() {
  return render(
    <AgentAttachmentsProvider>
      <Harness />
    </AgentAttachmentsProvider>,
  );
}

// ── Plan A of the leaner chat's dev check, in the Dataflow Builder's chat as
// the dock draws it (#1664) ────────────────────────────────────────────────
/** Its nodes, by ref and title, and its connections with the input each
 *  feeds. */
const PLAN_A: Array<[ref: string, title: string]> = [
  ["branches", "CPL branch locations"],
  ["zips", "Chicago ZIP boundaries"],
  ["points", "Branches as points"],
  ["join", "Branch in ZIP"],
  ["perZip", "Branches per ZIP"],
  ["chart", "Branch count by ZIP"],
];
const PLAN_A_LINKS: Array<[string, string, string]> = [
  ["branches", "points", "in"],
  ["points", "join", "in"],
  ["zips", "join", "in_1"],
  ["join", "perZip", "in"],
  ["perZip", "chart", "in"],
];
const PLAN_A_IDS = Object.fromEntries(PLAN_A.map(([ref]) => [ref, `n-${ref}`]));
const PLAN_A_KIND = "test.stopped-solve/python@1";
/** Its nodes on the canvas, which the plan line names them by. */
const mockFlowNodes = PLAN_A.map(([ref, title]) => ({ id: `n-${ref}`, data: { nodeType: PLAN_A_KIND, title } }));

/** The Dataflow Builder as the listing says it: its plan landed, its ledger
 *  at *nodeStates*, and the loaders whose candidates its chat holds, which it
 *  waits for the person to pick (*waitsForYou*). */
const planABuilder = (nodeStates: Record<string, string>, waitsForYou: string[] = []) => ({
  ...attachment,
  coord: "agent.curio.dataflow-builder@1",
  name: "Dataflow Builder",
  category: "canvas",
  hooks: ["canvas"],
  // It plans the dataflow and solves it: its chat holds the plan line.
  capabilities: ["dataflow.orchestrate"],
  planProposal: {
    proposalId: "pp1",
    tool: "dataflow.plan.write",
    nodeId: "",
    summary: "Plan · 6 nodes",
    status: "applied",
    appliedRefs: PLAN_A.map(([ref]) => ref),
    nodeIds: PLAN_A_IDS,
  },
  builderSession: { phase: "applied", planProposalId: "pp1", appliedPlanId: "pp1", nodeStates, nodeIds: PLAN_A_IDS },
  waitsForYou,
});
/** At the pause: the branches loaded and made points, the join landed with
 *  its starter; Chicago ZIP boundaries waits for its source. */
const PLAN_A_AT_THE_PAUSE = {
  branches: "validated",
  zips: "created",
  points: "validated",
  join: "approved",
  perZip: "created",
  chart: "created",
};

/** The plan's card, in the Dataflow Builder's chat. */
const PLAN_A_CARD = {
  role: "agent",
  text: "I planned it.",
  content: [
    {
      type: "change",
      changeId: "c-plan",
      tool: "dataflow.plan.write",
      kind: "plan",
      planId: "pp1",
      summary: "Plan · 6 nodes",
      status: "applied",
      lines: [],
      plan: {
        goal: "count the branches per ZIP",
        nodes: PLAN_A.map(([ref, title]) => ({ ref, nodeType: PLAN_A_KIND, title, intent: title })),
        edgeCount: PLAN_A_LINKS.length,
        edges: PLAN_A_LINKS.map(([from, to]) => ({
          from,
          to,
          fromLabel: PLAN_A.find(([r]) => r === from)![1],
          toLabel: PLAN_A.find(([r]) => r === to)![1],
        })),
      },
    },
  ],
} as unknown as AgentSessionTurn;

/** The canvas as the dock reads it (`canvasReading`): every node runs code
 *  but the chart; those of *withCode* hold some. */
const planACanvasReading = (withCode: string[]) =>
  JSON.stringify({
    nodes: PLAN_A.map(([ref, title]) => ({ id: `n-${ref}`, name: title, runsCode: ref !== "chart", hasCode: withCode.includes(ref) })),
    edges: PLAN_A_LINKS.map(([from, to, slot]) => ({ source: `n-${from}`, target: `n-${to}`, sourceHandle: "out", targetHandle: slot })),
  });

/** A row of the plan's card, by its node's ref. */
const planRow = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;
/** The plan line's words while nothing runs, and the line, with its action. */
const planWords = () => document.querySelector<HTMLElement>("[data-curio-plan-words]");
const planLine = () => planWords()!.closest<HTMLElement>('[role="group"]')!;

/** The Dataflow Builder's chat as the dock draws it: the real panel with its
 *  plan line and plan A's card, the canvas's reading and the waits the Solve
 *  said (`upstreamGraphOf`), and the hold of Solve this node on Branches per
 *  ZIP (`solveNodeHoldFor`); with buttons to open the chat (which re-attaches
 *  to a Solve the listing says runs), for the plan's Solve, its Stop and a
 *  pick. *withCode* says which nodes hold code now. */
const PlanAChat: React.FC<{ withCode: () => string[] }> = ({ withCode }) => {
  const ctx = useAgentAttachmentsContext();
  const builder = ctx?.attachments.find((a) => a.attachmentId === "a1");
  if (!ctx || !builder?.builderSession) return null;
  const upstream = upstreamGraphOf(planACanvasReading(withCode()), ctx.attachments, ctx.solveWaiting);
  const hold = solveNodeHoldFor("n-perZip", ctx.attachments, ctx.simulating, upstream);
  return (
    <>
      <button onClick={() => ctx.openChat("a1")}>open-plan-chat</button>
      <button onClick={() => void ctx.solveAttachment("a1").catch(() => undefined)}>solve-plan</button>
      <button onClick={() => void ctx.cancelSolve("a1")}>stop</button>
      <button
        onClick={() =>
          void ctx.recordDatasetSelection("a-finder", [{ id: "chicago-zips" }] as never, "d1").catch(() => undefined)
        }
      >
        pick
      </button>
      <div data-testid="plan-solve-waiting">
        {(ctx.solveWaiting["a1"] ?? []).map((w) => `${w.nodeId}:${w.kind}`).join("|") || "∅"}
      </div>
      <div data-testid="solve-this-node">{hold?.hint ?? "∅"}</div>
      <AgentChatPanel
        attachment={builder}
        turns={[PLAN_A_CARD]}
        // What runs on the plan now, as the dock hands it the chat.
        solveProgress={ctx.solveProgress["a1"]}
        solveErrors={ctx.solveErrors["a1"]}
        solveNotices={ctx.solveNotices["a1"]}
        solveWaiting={ctx.solveWaiting["a1"]}
        solveRemedies={ctx.solveRemedies["a1"]}
        solveEndedBy={ctx.solveEndedBy["a1"] ?? null}
        upstream={upstream}
        onSolve={async () => undefined}
        onSolvePlanNode={async (ref) => {
          await ctx.validateNode("a1", { ref });
        }}
        onRunPlanNode={async () => undefined}
        onSend={async () => undefined}
        onClose={() => undefined}
      />
    </>
  );
};

/** Plan A's chat under the real provider; *withCode* says which nodes hold
 *  code now. */
function renderPlanAChat(withCode: () => string[]) {
  return render(
    <MemoryRouter>
      <AgentAttachmentsProvider>
        <PlanAChat withCode={withCode} />
      </AgentAttachmentsProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  api.listAttachments.mockResolvedValue({ attachments: [attachment] });
  api.getSession.mockResolvedValue({
    attachmentId: "a1",
    sessionId: "s1",
    turns: [
      { role: "user", text: "old-q" },
      { role: "agent", text: "old-a" },
    ],
  });
  api.runAttachment.mockResolvedValue({ attachmentId: "a1", coord: "c", reply: "fresh" });
  api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta) => {
    onDelta("fre");
    onDelta("sh");
    return { reply: "fresh", executionId: "e1", usage: { inputTokens: 7, outputTokens: 9 } };
  });
  // No room holds this tab (no CollaborationProvider): it follows its own
  // asks over HTTP, and a follow finds no ask unless a test scripts one.
  api.followTurn.mockRejectedValue(Object.assign(new Error("no such ask for this attachment"), { status: 404 }));
  api.askTurn.mockResolvedValue({ askId: "x", attachmentId: "a1", state: "running" });
  api.detachAttachment.mockResolvedValue({ attachmentId: "a1", detached: true });
  api.clearSession.mockResolvedValue({ attachmentId: "a1", sessionId: "s1", turns: [] });
  api.updateAttachmentIntent.mockResolvedValue({ ...attachment, intent: "x", intentEdited: true });
  api.updateAttachmentTitle.mockResolvedValue({
    ...attachment,
    title: "New Name",
    titleEdited: true,
  });
});

describe("AgentAttachmentsProvider chat state", () => {
  it("openChat hydrates the transcript from the server session", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("user:old-q|agent:old-a"),
    );
    expect(api.getSession).toHaveBeenCalledWith("p1", "a1");
  });

  it("close + reopen restores the transcript without refetching", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("close"));
    expect(screen.getByTestId("selected")).toHaveTextContent("none");
    fireEvent.click(screen.getByText("open"));
    expect(screen.getByTestId("selected")).toHaveTextContent("a1");
    // Cached transcript still there, no second session fetch.
    expect(screen.getByTestId("turns")).toHaveTextContent("user:old-q|agent:old-a");
    expect(api.getSession).toHaveBeenCalledTimes(1);
  });

  it("sendMessage appends the user turn and the reply", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent(
        "user:old-q|agent:old-a|user:hi|agent:fresh",
      ),
    );
  });

  it("the finalized turn keeps the run's executionId and Actual usage", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("agent:fresh"),
    );
    // Hydrated turns have no record (old session); the new run's does.
    expect(screen.getByTestId("executions")).toHaveTextContent("∅|∅|∅|e1:7/9");
  });

  it("the finalized turn keeps the run's typed content parts", async () => {
    const parts = [
      { type: "suggestedPrompts" as const, primary: "Next", alternatives: ["Alt"] },
    ];
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta) => {
      onDelta("fresh");
      return { reply: "fresh", executionId: "e1", usage: null, content: parts };
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("agent:fresh"),
    );
    expect(screen.getByTestId("contents")).toHaveTextContent("∅|∅|∅|suggestedPrompts");
  });

  it("a done frame without execution fields finalizes a plain turn", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta) => {
      onDelta("fresh");
      return { reply: "fresh" }; // old server: no executionId/usage
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("agent:fresh"),
    );
    expect(screen.getByTestId("executions")).toHaveTextContent("∅|∅|∅|∅");
  });

  it("a pre-delta stream failure follows the ask by its id, never asking again", async () => {
    // The turn runs on the server: a broken answer leaves it running there,
    // so the tab follows that ask instead of asking a second time.
    api.runAttachmentStream.mockRejectedValue(new Error("stream broke"));
    api.followTurn.mockImplementation(
      followed(runningView("e3"), { seq: 3, event: "delta", data: { text: "fresh" } },
               { seq: 4, event: "done", data: { reply: "fresh", executionId: "e3", usage: null } }),
    );
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("user:hi|agent:fresh"),
    );
    expect(api.followTurn).toHaveBeenCalledTimes(1);
    const askId = api.runAttachmentStream.mock.calls[0][6];
    expect(askId).toMatch(/^[0-9a-f]{32}$/);
    expect(api.followTurn.mock.calls[0].slice(0, 3)).toEqual(["p1", "a1", askId]);
    expect(api.runAttachment).not.toHaveBeenCalled();
    expect(api.runAttachmentStream).toHaveBeenCalledTimes(1);
  });

  it("a broken stream whose ask cannot be followed appends the stream's error turn", async () => {
    api.runAttachmentStream.mockRejectedValue(new Error("stream broke"));
    api.followTurn.mockRejectedValue(Object.assign(new Error("no such ask for this attachment"), { status: 404 }));
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("user:hi|agent:(error) stream broke"),
    );
    expect(api.followTurn).toHaveBeenCalledTimes(1);
    expect(api.runAttachment).not.toHaveBeenCalled();
  });

  it("an HTTP error (quota 429) renders directly without a fallback", async () => {
    const denial = Object.assign(new Error("daily agent-run limit reached (200/day)"), {
      status: 429,
      body: { quota: true, resetAt: "2026-07-23T00:00:00+00:00" },
    });
    api.runAttachmentStream.mockRejectedValue(denial);
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent(/daily agent-run limit reached.*resets/),
    );
    expect(api.runAttachment).not.toHaveBeenCalled();
  });

  it("deltas grow the live agent turn before done finalizes it", async () => {
    let release: () => void = () => undefined;
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta) => {
      onDelta("fre");
      await new Promise<void>((r) => {
        release = r;
      });
      onDelta("sh");
      return { reply: "fresh" };
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    fireEvent.click(screen.getByText("send"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("user:hi|agent:fre"));
    release();
    await waitFor(() =>
      expect(screen.getByTestId("turns")).toHaveTextContent("user:hi|agent:fresh"),
    );
  });

  it("detach drops the cached transcript", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("detach"));
    });
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent(""));
    expect(api.detachAttachment).toHaveBeenCalledWith("p1", "a1");
  });

  it("clearConversation empties the transcript via the server", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("clear"));
    });
    expect(api.clearSession).toHaveBeenCalledWith("p1", "a1");
    expect(screen.getByTestId("turns")).toHaveTextContent("");
  });
});

describe("AgentAttachmentsProvider conversation titles (memo dev/25)", () => {
  it("saveTitle PATCHes the title then reloads the listing", async () => {
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("titles")).toHaveTextContent("∅"));
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, title: "New Name", titleEdited: true }],
    });
    await act(async () => {
      fireEvent.click(screen.getByText("rename"));
    });
    expect(api.updateAttachmentTitle).toHaveBeenCalledWith("p1", "a1", "New Name");
    await waitFor(() => expect(screen.getByTestId("titles")).toHaveTextContent("New Name"));
  });

  it("a send on an untitled attachment reloads the listing afterwards", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    const before = api.listAttachments.mock.calls.length;
    // The server minted a title during the first exchange.
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, title: "Fresh Title" }],
    });
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    await waitFor(() =>
      expect(api.listAttachments.mock.calls.length).toBe(before + 1),
    );
    await waitFor(() => expect(screen.getByTestId("titles")).toHaveTextContent("Fresh Title"));
  });

  it("a send on an already-titled attachment does not reload", async () => {
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, title: "Already Titled" }],
    });
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId("titles")).toHaveTextContent("Already Titled"),
    );
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    const before = api.listAttachments.mock.calls.length;
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("agent:fresh"));
    expect(api.listAttachments.mock.calls.length).toBe(before);
  });

  it("a failed send does not reload even when untitled", async () => {
    api.runAttachmentStream.mockRejectedValue(
      Object.assign(new Error("denied"), { status: 429 }),
    );
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    const before = api.listAttachments.mock.calls.length;
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("denied"));
    expect(api.listAttachments.mock.calls.length).toBe(before);
  });
});

describe("AgentAttachmentsProvider review proposals (memo dev/41)", () => {
  it("applyProposal calls the endpoint then refreshes transcript and listing", async () => {
    api.applyProposal.mockResolvedValue({ attachmentId: "a1", proposalId: "p1", status: "applied" });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    api.getSession.mockClear();
    api.listAttachments.mockClear();
    await act(async () => {
      fireEvent.click(screen.getByText("apply"));
    });
    expect(api.applyProposal).toHaveBeenCalledWith("p1", "a1", "p1");
    // The transcript (statuses + result turn) and the listing (activeProposal
    // mirror) are both refreshed so the outcome arrives together.
    expect(api.getSession).toHaveBeenCalledWith("p1", "a1");
    expect(api.listAttachments).toHaveBeenCalled();
  });

  it("a 409 conflict still refreshes (the proposal was marked stale server-side)", async () => {
    api.applyProposal.mockRejectedValue(
      Object.assign(new Error("the node changed since this was proposed"), { status: 409 }),
    );
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    api.getSession.mockClear();
    await act(async () => {
      fireEvent.click(screen.getByText("apply"));
    });
    expect(api.getSession).toHaveBeenCalledWith("p1", "a1");
  });
});

describe("AgentAttachmentsProvider grounded context (memo dev/44)", () => {
  it("sendMessage forwards the composed context to the stream call", async () => {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("send-ctx"));
    });
    expect(api.runAttachmentStream).toHaveBeenCalledWith(
      "p1",
      "a1",
      "hi",
      expect.any(Function),
      expect.any(Function),
      "LIVE-TRILL",
      expect.stringMatching(/^[0-9a-f]{32}$/),
    );
  });

  it("a broken stream sends the message and its context once: the ask is followed, never asked again", async () => {
    api.runAttachmentStream.mockRejectedValue(new Error("stream broke"));
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("send-ctx"));
    });
    expect(api.runAttachmentStream).toHaveBeenCalledTimes(1);
    expect(api.runAttachmentStream.mock.calls[0][5]).toBe("LIVE-TRILL");
    const askId = api.runAttachmentStream.mock.calls[0][6];
    expect(api.followTurn.mock.calls.map((call) => call.slice(0, 3))).toEqual([["p1", "a1", askId]]);
    expect(api.runAttachment).not.toHaveBeenCalled();
    expect(api.askTurn).not.toHaveBeenCalled();
  });
});

describe("AgentAttachmentsProvider apply→canvas bridge (memo dev/48 §3.3)", () => {
  const events: unknown[] = [];
  let unsubscribe: () => void = () => undefined;

  beforeEach(() => {
    events.length = 0;
    const { subscribeAgentCanvasMutations } = jest.requireActual(
      "../../services/agents/agentEvents",
    );
    unsubscribe = subscribeAgentCanvasMutations((m: unknown) => events.push(m));
  });

  afterEach(() => unsubscribe());

  it("a change that landed during a reply reaches the canvas from its stream event, marked landed and asked here", async () => {
    const canvas = { kind: "node-created", node: { id: "nid", type: "curio.builtin/python-computation", content: "c", x: 1, y: 2 } };
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("change", { changeId: "c1", attachmentId: "a1", tool: "node.create", canvas });
      onDelta("added");
      return { reply: "added", executionId: "e1", content: [{ type: "change", changeId: "c1" } as never] };
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    api.listAttachments.mockClear();
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    // This tab sent the ask: its change is marked as asked here.
    expect(events).toEqual([{ ...canvas, landed: true, byThisTab: true }]);
    // The change moved the attachment's changes and plan: the listing reloads.
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
  });

  it("a change a followed ask lands after the tab follows it reaches the canvas, marked landed and asked here", async () => {
    const canvas = { kind: "node-content-applied" as const, nodeId: "n1", content: "print(2)", agent: "Node Builder" };
    api.runAttachmentStream.mockRejectedValue(new Error("stream broke"));
    api.followTurn.mockImplementation(
      followed(
        runningView("e1"),
        { seq: 3, event: "change", data: { changeId: "c1", attachmentId: "a1", tool: "node.content.write", canvas } },
        { seq: 4, event: "done", data: { reply: "written", executionId: "e1", usage: null } },
      ),
    );
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    expect(events).toEqual([{ ...canvas, landed: true, byThisTab: true }]);
    expect(api.runAttachment).not.toHaveBeenCalled();
  });

  it("an Undo posts the change, hands its answer's canvas mutations on marked landed, asked here and undone, and refreshes", async () => {
    const restored = { kind: "node-content-applied" as const, nodeId: "n1", content: "print(1)", agent: "Undid Node Builder's change" };
    api.undoChange.mockResolvedValue({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [restored] });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    api.getSession.mockClear();
    api.listAttachments.mockClear();
    await act(async () => {
      fireEvent.click(screen.getByText("undo-change"));
    });
    expect(api.undoChange).toHaveBeenCalledWith("p1", "a1", "c1");
    // The Undo was clicked here: its mutations are marked as this tab's, and
    // as the Undo's.
    expect(events).toEqual([{ ...restored, landed: true, byThisTab: true, undone: true }]);
    // The card says undone, from the transcript and the listing.
    expect(api.getSession).toHaveBeenCalledWith("p1", "a1");
    expect(api.listAttachments).toHaveBeenCalled();
  });

  it("an Undo that takes a node out tells the others this tab removed it", async () => {
    const gone = { kind: "plan-removals" as const, planId: "undo:c1", removedNodeIds: ["n2"], removedEdgeIds: ["e1"] };
    api.undoChange.mockResolvedValue({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [gone] });
    mockNoteRemoval.mockClear();
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("undo-change"));
    });
    expect(mockNoteRemoval).toHaveBeenCalledWith(["n2"]);
    expect(events).toEqual([{ ...gone, landed: true, byThisTab: true, undone: true }]);
  });

  it("an Undo that asks first (people typed into the plan's nodes) changes nothing on the canvas, tells no tab of a removal, and still refreshes", async () => {
    const typed = [{ nodeId: "n2", name: "Count", by: [{ account: "1", name: "Ana" }] }];
    api.undoChange.mockResolvedValue({ attachmentId: "a1", changeId: "c1", status: "applied", canvas: [], typed });
    mockNoteRemoval.mockClear();
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    api.getSession.mockClear();
    await act(async () => {
      fireEvent.click(screen.getByText("undo-change"));
    });
    expect(api.undoChange).toHaveBeenCalledWith("p1", "a1", "c1");
    expect(events).toEqual([]);
    expect(mockNoteRemoval).not.toHaveBeenCalled();
    expect(api.getSession).toHaveBeenCalledWith("p1", "a1");
  });

  it("an Undo anyway asks the server to undo the plan all the same, and hands its canvas mutations on", async () => {
    const gone = { kind: "graph-created" as const, planId: "undo:c1", nodes: [], edges: [], removedNodeIds: ["n2"], removedEdgeIds: [] };
    const typed = [{ nodeId: "n2", name: "Count", by: [{ account: "1", name: "Ana" }] }];
    api.undoChange.mockResolvedValue({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [gone], typed });
    mockNoteRemoval.mockClear();
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("undo-change-anyway"));
    });
    expect(api.undoChange).toHaveBeenCalledWith("p1", "a1", "c1", true);
    expect(mockNoteRemoval).toHaveBeenCalledWith(["n2"]);
    expect(events).toEqual([{ ...gone, landed: true, byThisTab: true, undone: true }]);
  });

  it("an Undo someone refused (they changed it after) changes nothing on the canvas and still refreshes", async () => {
    api.undoChange.mockRejectedValue(
      Object.assign(new Error("Ana changed this node after; nothing was undone."), { status: 409 }),
    );
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    api.getSession.mockClear();
    await act(async () => {
      fireEvent.click(screen.getByText("undo-change"));
    });
    expect(events).toEqual([]);
    expect(api.getSession).toHaveBeenCalledWith("p1", "a1");
  });

  it("a validated node's code that landed reaches the canvas from the validate stream", async () => {
    const canvas = { kind: "node-content-applied", nodeId: "n1", content: "x = 2", agent: "Node Builder" };
    api.validateNode.mockImplementation(async (_p, _a, _t, onEvent) => {
      onEvent("round_verdict", { round: 1, verdict: "pass" });
      onEvent("change", { changeId: "c9", attachmentId: "a2", tool: "node.content.write", canvas });
      return { verdict: "pass", changeId: "c9" };
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("validate-node"));
    });
    expect(api.validateNode).toHaveBeenCalledWith("p1", "a1", { ref: "ra" }, expect.any(Function));
    expect(events).toEqual([{ ...canvas, landed: true }]);
  });

  // dev/105 A4 — the third live test: a package.install apply re-enlisted the
  // notes package, but the result carried no requiresRegistryRefresh, so the
  // registry stayed stale and the notes painted "Loading node…". The install
  // apply now declares the lockfile change; the SAME bridge branch pulses the
  // registry, here with no notes to place.
  it("a package-install apply dispatches package-nodes-created with no nodes (dev/105 A4)", async () => {
    api.applyProposal.mockResolvedValue({
      attachmentId: "a1",
      proposalId: "p1",
      status: "applied",
      mutationApplied: true,
      requiresRegistryRefresh: true,
      installedPackage: { dirName: "curio.notes@1", name: "Simple Notes" },
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("apply"));
    });
    expect(events).toEqual([
      {
        kind: "package-nodes-created",
        artifactDigest: "p1",
        packageDir: "curio.notes@1",
        nodes: [],
      },
    ]);
  });

  it("a package-draft apply dispatches package-nodes-created (dev/89 registry-before-canvas)", async () => {
    api.applyProposal.mockResolvedValue({
      attachmentId: "a1",
      proposalId: "p1",
      status: "applied",
      mutationApplied: true,
      requiresRegistryRefresh: true,
      installedPackage: { dirName: "ai.agent.notes@1", name: "Agent Notes" },
      createdNodes: [
        {
          id: "note-1",
          type: "ai.agent.notes/note-kind@1",
          content: "# Findings",
          x: 3,
          y: 4,
          title: "Research note",
          metadata: { appearance: { backgroundColor: "#fbd3e0" } },
        },
      ],
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("apply"));
    });
    expect(events).toEqual([
      {
        kind: "package-nodes-created",
        artifactDigest: "p1",
        packageDir: "ai.agent.notes@1",
        nodes: [
          {
            id: "note-1",
            type: "ai.agent.notes/note-kind@1",
            content: "# Findings",
            x: 3,
            y: 4,
            title: "Research note",
            metadata: { appearance: { backgroundColor: "#fbd3e0" } },
          },
        ],
      },
    ]);
  });

  it("a project.install apply repaints the AGENTS palette (dev/106)", async () => {
    api.applyProposal.mockResolvedValue({
      attachmentId: "a1",
      proposalId: "p1",
      status: "applied",
      installedCoord: "agent.curio.node-builder@1",
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("apply"));
    });
    await waitFor(() => expect(mockPaletteRefresh).toHaveBeenCalledTimes(1));
  });

  /** How often an apply that answers *result* has the Data Catalog's drawer
   * and the Datasets palette read their lists again, by the event they hear. */
  const listsReadAgain = async (result: Partial<AgentApplyResult>) => {
    const heard = jest.fn();
    window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, heard);
    try {
      api.applyProposal.mockResolvedValue({ attachmentId: "a1", proposalId: "p1", status: "applied", ...result });
      renderProvider();
      fireEvent.click(screen.getByText("open"));
      await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
      await act(async () => {
        fireEvent.click(screen.getByText("apply"));
      });
      expect(api.applyProposal).toHaveBeenCalledTimes(1);
      return heard.mock.calls.length;
    } finally {
      window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, heard);
    }
  };

  it.each<[string, Partial<AgentApplyResult>]>([
    ["a file or an aerial photo into the Data Catalog", { datasetId: "imported.photo", jobId: "j1" }],
    [
      "a dataset into the dataflow",
      { installedDataset: { id: "data.utk.chicago-boundary", name: "Chicago Boundary" } },
    ],
  ])("an apply that brings %s has the lists of datasets read again, once", async (_brought, result) => {
    expect(await listsReadAgain(result)).toBe(1);
  });

  it.each<[string, Partial<AgentApplyResult>]>([
    ["whose download still runs", { datasetId: null, jobId: "j1" }],
    ["of an agent", { installedCoord: "agent.curio.node-builder@1" }],
  ])("an apply %s leaves the lists of datasets as they are", async (_kind, result) => {
    expect(await listsReadAgain(result)).toBe(0);
  });

  it("a plain apply response (project.install / legacy) dispatches nothing", async () => {
    api.applyProposal.mockResolvedValue({
      attachmentId: "a1",
      proposalId: "p1",
      status: "applied",
      installedCoord: "agent.curio.node-builder@1",
    });
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    await act(async () => {
      fireEvent.click(screen.getByText("apply"));
    });
    expect(events).toEqual([]);
  });
});

/** Each fix of a network of lines has an Undo and a status of its own, while
 * its card stays applied until the last is undone (`network.fix`). */
describe("AgentAttachmentsProvider: an Undo of the fixes of a network of lines", () => {
  const events: unknown[] = [];
  let unsubscribe: () => void = () => undefined;
  /** The card as the server holds it, which each read of the chat answers. */
  let card: FixesCard = SEVEN_FIXES;
  /** The reasons the chat keeps, by the id of the card or of its fix, are *said*. */
  const keeps = (said: Record<string, string>) =>
    waitFor(() => expect(JSON.parse(screen.getByTestId("refusals").textContent ?? "")).toEqual(said));
  const idOfFix = (n: number) => `${SEVEN_FIXES.changeId}#${n}`;
  /** What the canvas is told of an Undo clicked here: the node's code as the
   * server wrote it. */
  const landed = [{ ...WHOLE_ANSWER.canvas[0], landed: true, byThisTab: true, undone: true }];
  const refusal = (why: string) => Object.assign(new Error(why), { status: 409 });
  /** Why fix 2 stays while fix 5 is there. */
  const buildsOn = UNDO_REFUSED.refused!.message;

  beforeEach(() => {
    events.length = 0;
    const { subscribeAgentCanvasMutations } = jest.requireActual("../../services/agents/agentEvents");
    unsubscribe = subscribeAgentCanvasMutations((m: unknown) => events.push(m));
    card = SEVEN_FIXES;
    api.getSession.mockImplementation(async () => ({
      attachmentId: "a1",
      sessionId: "s1",
      turns: [{ role: "agent", text: "I fixed 7 places.", content: [card] }],
    }));
  });

  afterEach(() => unsubscribe());

  async function opened() {
    renderProvider();
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("I fixed 7 places."));
  }

  async function clicks(button: string) {
    await act(async () => {
      fireEvent.click(screen.getByText(button));
    });
  }

  it("of one fix asks for it by its number, and its canvas lands though the change stays applied", async () => {
    await opened();
    api.undoChange.mockImplementationOnce(async () => {
      card = cardAfter(UNDO_ONE);
      return answerTo(UNDO_ONE);
    });
    await clicks("undo-fix-5");
    expect(UNDO_ONE.asks).toEqual({ fix: 5 });
    expect(UNDO_ONE.status).toBe("applied");
    expect(api.undoChange).toHaveBeenCalledWith("p1", "a1", SEVEN_FIXES.changeId, false, 5);
    expect(events).toEqual(landed);
    await keeps({});
    // The chat is read again after it, as after every Undo.
    expect(api.getSession).toHaveBeenCalledTimes(2);
  });

  it("of one fix that is refused changes no canvas and keeps why under that fix, while other fixes are undone, until it is asked again", async () => {
    await opened();
    api.undoChange.mockRejectedValueOnce(refusal(buildsOn));
    await clicks("undo-fix-2");
    expect(events).toEqual([]);
    await keeps({ [idOfFix(2)]: buildsOn });

    // Fix 5 goes. The card is as applied as it was, and fix 2 keeps its reason.
    api.undoChange.mockImplementationOnce(async () => {
      card = cardAfter(UNDO_ONE);
      return answerTo(UNDO_ONE);
    });
    await clicks("undo-fix-5");
    expect(events).toEqual(landed);
    await keeps({ [idOfFix(2)]: buildsOn });

    // Asked again, fix 2 says nothing of its last refusal while the server works.
    let answered: (value: unknown) => void = () => undefined;
    api.undoChange.mockImplementationOnce(() => new Promise((resolve) => (answered = resolve)) as never);
    await clicks("undo-fix-2");
    await keeps({});
    card = cardWithout(card, [2], 6);
    await act(async () => {
      answered({ ...answerTo(UNDO_ONE), network: card.network });
    });
    await keeps({});
    expect(events).toEqual([...landed, ...landed]);
  });

  it("of all that kept one lands the rest, and keeps why under the one that stayed, across a new read of the chat, until someone undoes it", async () => {
    await opened();
    // The one answer the cases file holds whole is the one this Undo gets.
    expect(answerTo(UNDO_ALL_BUT_ONE)).toEqual(WHOLE_ANSWER);
    api.undoChange.mockImplementationOnce(async () => {
      card = cardAfter(UNDO_ALL_BUT_ONE);
      return WHOLE_ANSWER;
    });
    await clicks("undo-fixes");
    expect(api.undoChange).toHaveBeenCalledWith("p1", "a1", SEVEN_FIXES.changeId);
    expect(events).toEqual(landed);
    const [{ n, message }] = UNDO_ALL_BUT_ONE.kept!;
    expect(n).toBe(2);
    await keeps({ [idOfFix(2)]: message });

    // An action on another card reads the chat again: the reason stays.
    api.undoChange.mockResolvedValue({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [] });
    const reads = api.getSession.mock.calls.length;
    await clicks("undo-change");
    expect(api.getSession).toHaveBeenCalledTimes(reads + 1);
    await keeps({ [idOfFix(2)]: message });

    // Someone else undid fix 2 since: the next read leaves its reason nothing to say.
    card = cardAfter(UNDO_ALL);
    await clicks("undo-change");
    await keeps({});
  });

  it("of all that is refused keeps why on the card, in place of what its fixes' own Undos were told, until a fix is asked for", async () => {
    await opened();
    api.undoChange.mockRejectedValueOnce(refusal(buildsOn));
    await clicks("undo-fix-2");
    await keeps({ [idOfFix(2)]: buildsOn });

    const why = "This dataflow could not be written. Nothing was undone.";
    api.undoChange.mockRejectedValueOnce(refusal(why));
    await clicks("undo-fixes");
    await keeps({ [SEVEN_FIXES.changeId]: why });

    api.undoChange.mockImplementationOnce(async () => {
      card = cardAfter(UNDO_ONE);
      return answerTo(UNDO_ONE);
    });
    await clicks("undo-fix-5");
    await keeps({});
    expect(events).toEqual(landed);
  });
});

describe("AgentAttachmentsProvider delegate activity lines (memo dev/48)", () => {
  it("delegate events render transient lines, the hand-off's naming the agent it asks, and clear on finalize", async () => {
    const seen: string[][] = [];
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("delegate_requested", { capability: "node.content.generate" });
      onEvent?.("delegate_started", {
        capability: "node.content.generate", coord: "agent.curio.node-builder@1", name: "Node Builder", shipped: true,
      });
      onEvent?.("delegate_result", { capability: "node.content.generate", coord: "agent.curio.node-builder@1", status: "ok", durationMs: 12 });
      onDelta("done");
      return { reply: "done", executionId: "e9", usage: null };
    });
    const Probe: React.FC = () => {
      const ctx = useAgentAttachmentsContext();
      if (!ctx) return null;
      seen.push(ctx.toolActivity["a1"] ?? []);
      return (
        <button onClick={() => void ctx.sendMessage("a1", "go")}>send-delegate</button>
      );
    };
    render(
      <AgentAttachmentsProvider>
        <Probe />
      </AgentAttachmentsProvider>,
    );
    await act(async () => {
      fireEvent.click(screen.getByText("send-delegate"));
    });
    const flat = seen.flat();
    // The hand-off names the agent it asks in words, never its capability.
    expect(flat).toContain("Asking the Node Builder …");
    expect(flat.filter((line) => line.includes("node.content.generate"))).toEqual([]);
    expect(flat).toContain("agent.curio.node-builder@1 · ok");
    // Transient: cleared once the turn finalizes.
    expect(seen[seen.length - 1]).toEqual([]);
  });

  // A builder's check: the hand-off names the Evaluator and the node, then
  // the node's run says it keeps nothing, with the run's own clock, and how
  // the run ended gives the turn's clock back.
  it.each([
    ["ran", "Grid ran in 58s. The Evaluator checks what it made, then its code …"],
    ["failed", "Grid's run failed after 58s. The Evaluator reads the error, then checks its code …"],
  ])("a check whose node %s says so, and the run's clock comes and goes with it", async (outcome, endedLine) => {
    const seen: Array<{ lines: string[]; checkRun: unknown }> = [];
    const runStartedAt = Math.floor(Date.now() / 1000) - 50;
    const gates = [0, 1].map(() => {
      let open: () => void = () => undefined;
      const opened = new Promise<void>((resolve) => { open = resolve; });
      return { open, opened };
    });
    const check = {
      capability: "content.quality.evaluate", name: "Evaluator", shipped: true, nodeId: "grid", nodeTitle: "Grid",
    };
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("delegate_requested", { capability: "content.quality.evaluate" });
      onEvent?.("delegate_started", {
        capability: "content.quality.evaluate", coord: "agent.curio.generated-content-evaluator@1",
        name: "Evaluator", shipped: true, checkOf: "Grid",
      });
      onEvent?.("check_run_started", { ...check, startedAt: runStartedAt });
      await gates[0].opened;
      onEvent?.("check_run_ended", { ...check, outcome, durationMs: 58000 });
      await gates[1].opened;
      onEvent?.("delegate_result", { capability: "content.quality.evaluate", name: "Evaluator", status: "ok" });
      onDelta("done");
      return { reply: "done", executionId: "e-check", usage: null };
    });
    const Probe: React.FC = () => {
      const ctx = useAgentAttachmentsContext();
      if (!ctx) return null;
      seen.push({ lines: ctx.toolActivity["a1"] ?? [], checkRun: ctx.runStatus["a1"]?.checkRun ?? null });
      return <button onClick={() => void ctx.sendMessage("a1", "Check the code you wrote for Grid")}>send-check</button>;
    };
    render(
      <AgentAttachmentsProvider>
        <Probe />
      </AgentAttachmentsProvider>,
    );
    await act(async () => {
      fireEvent.click(screen.getByText("send-check"));
    });
    expect(seen[seen.length - 1].lines).toEqual([
      "Asking the Evaluator to check Grid's code …",
      "Running Grid once for the Evaluator's check. Nothing it makes is kept.",
    ]);
    expect(seen[seen.length - 1].checkRun).toEqual({ title: "Grid", startedAt: runStartedAt * 1000 });
    await act(async () => gates[0].open());
    expect(seen[seen.length - 1].lines[seen[seen.length - 1].lines.length - 1]).toBe(endedLine);
    expect(seen[seen.length - 1].checkRun).toBeNull();
    await act(async () => gates[1].open());
    expect(seen[seen.length - 1].lines).toEqual([]);
  });

  // An agent of the account's own, not one Curio ships, is named alone and
  // never with "the": a hand-off to it, one that asks it to check a node, and
  // that check's run.
  it.each([
    ["ran", "Grid ran in 58s. Ana's cleaner checks what it made, then its code …"],
    ["failed", "Grid's run failed after 58s. Ana's cleaner reads the error, then checks its code …"],
  ])("an agent of the account's own is named alone, in its hand-offs and its check whose node %s", async (
    outcome, endedLine,
  ) => {
    const seen: string[][] = [];
    let open: () => void = () => undefined;
    const opened = new Promise<void>((resolve) => { open = resolve; });
    const cleaner = { coord: "agent.ana.cleaner@1", name: "Ana's cleaner", shipped: false };
    const check = {
      capability: "content.quality.evaluate", name: "Ana's cleaner", shipped: false, nodeId: "grid", nodeTitle: "Grid",
    };
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("delegate_started", { capability: "node.content.generate", ...cleaner });
      onEvent?.("delegate_result", { capability: "node.content.generate", ...cleaner, status: "ok" });
      onEvent?.("delegate_started", { capability: "content.quality.evaluate", ...cleaner, checkOf: "Grid" });
      onEvent?.("check_run_started", { ...check, startedAt: Math.floor(Date.now() / 1000) });
      onEvent?.("check_run_ended", { ...check, outcome, durationMs: 58000 });
      await opened;
      onDelta("done");
      return { reply: "done", executionId: "e-own-agent", usage: null };
    });
    const Probe: React.FC = () => {
      const ctx = useAgentAttachmentsContext();
      if (!ctx) return null;
      seen.push(ctx.toolActivity["a1"] ?? []);
      return <button onClick={() => void ctx.sendMessage("a1", "Clean Grid's rows, then check its code")}>send-own</button>;
    };
    render(
      <AgentAttachmentsProvider>
        <Probe />
      </AgentAttachmentsProvider>,
    );
    await act(async () => {
      fireEvent.click(screen.getByText("send-own"));
    });
    expect(seen[seen.length - 1]).toEqual([
      "Asking Ana's cleaner …",
      "Ana's cleaner · ok",
      "Asking Ana's cleaner to check Grid's code …",
      "Running Grid once for Ana's cleaner's check. Nothing it makes is kept.",
      endedLine,
    ]);
    await act(async () => open());
    expect(seen[seen.length - 1]).toEqual([]);
  });
});

describe("AgentAttachmentsProvider lines that stay under a reply (#447, #243)", () => {
  const REFUSAL =
    "refused by the egress policy: host '127.0.0.1' resolves to a non-public address - refused";
  const NO_CHANGE = "No changes were made to the canvas";
  // What the Node Builder's manifest declares: the panel says a reply changed
  // nothing for an agent that declares node.build.
  const nodeBuilder = {
    ...attachment,
    coord: "agent.curio.node-builder@1",
    name: "Node Builder",
    capabilities: ["node.build", "dataset.fetch.author", "node.content.generate"],
  };

  /** The live chat: the provider's transcript and tool lines in the real panel. */
  function renderChat(chat: typeof attachment, seen: string[][] = []) {
    const ChatProbe: React.FC = () => {
      const ctx = useAgentAttachmentsContext();
      if (!ctx) return null;
      seen.push(ctx.toolActivity["a1"] ?? []);
      return (
        <>
          <button onClick={() => void ctx.sendMessage("a1", "go")}>send-go</button>
          <AgentChatPanel
            attachment={chat}
            turns={ctx.transcripts["a1"] ?? []}
            toolActivity={ctx.toolActivity["a1"] ?? []}
            onSend={async () => undefined}
            onClose={() => undefined}
          />
        </>
      );
    };
    return render(
      <MemoryRouter>
        <AgentAttachmentsProvider>
          <ChatProbe />
        </AgentAttachmentsProvider>
      </MemoryRouter>,
    );
  }

  it("a refused web.fetch keeps its reason under the reply once the turn ends (#447)", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("tool_requested", { tool: "web.fetch" });
      onEvent?.("tool_started", { tool: "web.fetch" });
      onEvent?.("tool_result", { tool: "web.fetch", status: "error", reason: REFUSAL, egress: true });
      onDelta("I could not reach that address.");
      return { reply: "I could not reach that address.", executionId: "e5", usage: null };
    });
    const seen: string[][] = [];
    renderChat(attachment, seen);
    await act(async () => {
      fireEvent.click(screen.getByText("send-go"));
    });
    // While the run streams, the tool line already names the refusal...
    expect(seen.flat()).toContain(`web.fetch · ${REFUSAL}`);
    // ...the transient lines are gone once the turn ends...
    expect(seen[seen.length - 1]).toEqual([]);
    // ...and the refusal stays under the reply, in plain words (its tool's id
    // is Show run details').
    expect(screen.getByText("I could not reach that address.")).toBeInTheDocument();
    expect(screen.getByText(`A page read was ${REFUSAL}`)).toBeInTheDocument();
  });

  it("a Node Builder reply with only a dataflow.read call says nothing changed on the canvas (#243)", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("tool_requested", { tool: "dataflow.read" });
      onEvent?.("tool_started", { tool: "dataflow.read" });
      onEvent?.("tool_result", { tool: "dataflow.read", status: "ok" });
      onDelta("I have now added a new node to your dataflow.");
      return { reply: "I have now added a new node to your dataflow.", executionId: "e6", usage: null };
    });
    renderChat(nodeBuilder);
    await act(async () => {
      fireEvent.click(screen.getByText("send-go"));
    });
    expect(screen.getByText("I have now added a new node to your dataflow.")).toBeInTheDocument();
    expect(screen.getByText(NO_CHANGE)).toBeInTheDocument();
  });

  it("a Node Builder reply that holds a node it added does not (#243)", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("tool_requested", { tool: "node.create" });
      onEvent?.("tool_result", { tool: "node.create", status: "applied" });
      onDelta("I added the node.");
      return {
        reply: "I added the node.",
        executionId: "e7",
        usage: null,
        content: [
          {
            type: "change",
            changeId: "c1",
            tool: "node.create",
            kind: "node",
            summary: "Created a new Python node",
            preview: "print(1)",
            status: "applied",
            lines: ["Python · PYTHON_COMPUTATION", "node n1"],
          },
        ],
      } as never;
    });
    renderChat(nodeBuilder);
    await act(async () => {
      fireEvent.click(screen.getByText("send-go"));
    });
    expect(screen.getByText("I added the node.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Change: Created a new Python node" })).toBeInTheDocument();
    expect(screen.queryByText(NO_CHANGE)).not.toBeInTheDocument();
  });

  it("a request for a tool the agent is not granted leaves no line (#447)", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("tool_requested", { tool: "dataflow.read" });
      // What the server sends for it: refused to the model only, with no reason.
      onEvent?.("tool_result", { tool: "dataflow.read", status: "refused" });
      onDelta("Done without it.");
      return { reply: "Done without it.", executionId: "e8", usage: null };
    });
    renderChat(attachment);
    await act(async () => {
      fireEvent.click(screen.getByText("send-go"));
    });
    expect(screen.getByText("Done without it.")).toBeInTheDocument();
    expect(screen.queryByText(/^dataflow\.read ·/)).not.toBeInTheDocument();
  });

  it("a node.create the turn recovered from leaves no line beside the change that landed (#447)", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("tool_requested", { tool: "node.create" });
      onEvent?.("tool_result", {
        tool: "node.create",
        status: "refused",
        reason: "template.content must be a non-empty string",
      });
      onEvent?.("tool_requested", { tool: "node.create" });
      onEvent?.("tool_result", { tool: "node.create", status: "applied" });
      onDelta("I added the node.");
      return {
        reply: "I added the node.",
        executionId: "e10",
        usage: null,
        content: [
          {
            type: "change",
            changeId: "c2",
            tool: "node.create",
            kind: "node",
            summary: "Created a new Python node",
            preview: "print(1)",
            status: "applied",
            lines: [],
          },
        ],
      } as never;
    });
    renderChat(nodeBuilder);
    await act(async () => {
      fireEvent.click(screen.getByText("send-go"));
    });
    expect(screen.getByRole("group", { name: "Change: Created a new Python node" })).toBeInTheDocument();
    expect(screen.queryByText(/^node\.create ·/)).not.toBeInTheDocument();
    expect(screen.queryByText(NO_CHANGE)).not.toBeInTheDocument();
  });

  it("a change still keeps the reason of a failed call no later call of its tool recovered (#447)", async () => {
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("tool_requested", { tool: "node.settings.write" });
      onEvent?.("tool_result", { tool: "node.settings.write", status: "refused", reason: "no such setting" });
      onEvent?.("tool_requested", { tool: "node.create" });
      onEvent?.("tool_result", { tool: "node.create", status: "applied" });
      onDelta("Added; the setting is not one it has.");
      return { reply: "Added; the setting is not one it has.", executionId: "e11", usage: null } as never;
    });
    renderChat(nodeBuilder);
    await act(async () => {
      fireEvent.click(screen.getByText("send-go"));
    });
    // In plain words: its tool's id is Show run details'.
    expect(screen.getByText("Changing a node's settings failed: no such setting")).toBeInTheDocument();
  });
});

describe("AgentAttachmentsProvider follow payload parity (dev/53)", () => {
  it("a pre-delta stream failure's followed ask keeps the content parts (the change card renders)", async () => {
    api.runAttachmentStream.mockRejectedValue(new Error("stream transport failed"));
    api.followTurn.mockImplementation(
      followed(runningView("e7"), {
        seq: 3,
        event: "done",
        data: {
          reply: "Here is the plan.",
          executionId: "e7",
          usage: { inputTokens: 5, outputTokens: 6 },
          content: [
            {
              type: "change",
              changeId: "c9",
              tool: "dataflow.plan.write",
              kind: "plan",
              planId: "plan-9",
              summary: "Plan · 2 nodes, 1 edges",
              preview: "Load…",
              status: "applied",
              lines: ["+2 nodes · +1 connection"],
            },
          ],
        },
      }),
    );
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    expect(api.followTurn).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("turns")).toHaveTextContent("Here is the plan.");
    // The followed turn carries the parts AND the execution record.
    expect(screen.getByTestId("contents")).toHaveTextContent("change");
    expect(screen.getByTestId("executions")).toHaveTextContent("e7:5/6");
    // A change that landed still triggers the listing reload (its changes, its plan).
    expect(api.listAttachments.mock.calls.length).toBeGreaterThan(1);
    expect(api.runAttachment).not.toHaveBeenCalled();
  });
});

describe("AgentAttachmentsProvider streamed solve (dev/63)", () => {
  const events: unknown[] = [];
  let unsubscribe: () => void = () => undefined;

  beforeEach(() => {
    events.length = 0;
    const { subscribeAgentCanvasMutations } = jest.requireActual(
      "../../services/agents/agentEvents",
    );
    unsubscribe = subscribeAgentCanvasMutations((m: unknown) => events.push(m));
  });

  afterEach(() => unsubscribe());

  it("records each failed node's reason from node_result and clears it when the next solve starts (dev/106)", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    // Typed as the stream's own resolution: `res` below is that promise's
    // resolve, so a bare `unknown` parameter is not assignable to it.
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void =
      () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res as (r: unknown) => void;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    const reason = "specialist not installed: Node Builder is not installed in this project";
    act(() => {
      emit("node_result", { nodeId: "n1", status: "failed", error: reason });
      emit("node_result", { nodeId: "n2", status: "failed", error: reason });
    });
    expect(screen.getByTestId("solve-errors")).toHaveTextContent(`n1:${reason}|n2:${reason}`);
    await act(async () => {
      finish({
        attachmentId: "a1",
        executionId: "e1",
        results: { n1: { status: "failed", error: reason }, n2: { status: "failed", error: reason } },
        appliedContents: [],
        builderSession: { phase: "applied" },
        reason,
      });
    });
    // Survives done (the pills need their why) …
    expect(screen.getByTestId("solve-errors")).toHaveTextContent("n1:");
    // … and clears the moment the next batch starts.
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalledTimes(2));
    expect(screen.getByTestId("solve-errors")).toHaveTextContent("∅");
    await act(async () => {
      finish({ attachmentId: "a1", executionId: "e2", results: {}, appliedContents: [], builderSession: { phase: "ready" } });
    });
  });

  it("dev/137: a later result clears what an earlier pass said about the node", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res as (r: unknown) => void;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    // Pass 1: n1 fails, n2 waits on it. This is the owner's `7a27b702` panel.
    act(() => {
      emit("solve_pass", { pass: 1, targets: ["n1", "n2"], waiting: [] });
      emit("node_result", { nodeId: "n1", status: "failed",
        error: "not fixed after 15 attempts: execution-error: SyntaxError: invalid syntax" });
      emit("node_result", { nodeId: "n2", status: "pending",
        reason: "upstream node 'n1' has no content yet; solve or fill it first" });
    });
    expect(screen.getByTestId("solve-errors")).toHaveTextContent("n1:not fixed after 15 attempts");
    expect(screen.getByTestId("solve-notices")).toHaveTextContent("n2:pending: upstream node 'n1' has no content yet");
    // Pass 2 attempts them again: the previous pass's lines go FIRST.
    act(() => {
      emit("solve_pass", { pass: 2, targets: ["n1", "n2"], waiting: [] });
    });
    expect(screen.getByTestId("solve-errors")).toHaveTextContent("∅");
    expect(screen.getByTestId("solve-notices")).toHaveTextContent("∅");
    // …and when they solve, nothing contradicts the pill.
    act(() => {
      emit("node_result", { nodeId: "n1", status: "solved", verdict: "pass", content: "df" });
      emit("node_result", { nodeId: "n2", status: "solved", verdict: "pass", content: "df" });
    });
    expect(screen.getByTestId("solve-errors")).toHaveTextContent("∅");
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:verified|n2:verified");
    await act(async () => {
      finish({
        attachmentId: "a1", executionId: "e1",
        results: { n1: { status: "solved" }, n2: { status: "solved" } },
        appliedContents: [], builderSession: { phase: "ready" },
        endedBy: "complete",
        waiting: [{ nodeId: "n2", kind: "upstream", reason: "upstream node 'n1' has no content yet" }],
      } as never);
    });
    // A session that finished everything waits for nothing — the other half of
    // the contradiction ("Finished — nothing left to do" over a pending line).
    expect(screen.getByTestId("solve-waiting")).toHaveTextContent("∅");
  });

  // A session that ended without finishing, out of time or stopped, waits for
  // nothing more either, once it ended: what still waits is the plan's
  // ledger's and the listing's to say (`waitsForYou`), which the refresh
  // after it reads. A list kept past the end held back every node below a
  // loader that a pick and its row's Solve built since. Review of #1664's
  // round 2, finding 2: until then such a session kept its list. And the
  // plan line, in these words, still goes to the pick the server says waits
  // (round 4): Show its sources, not Solve.
  it.each([
    ["budget", "Out of time"],
    ["stopped", "Stopped"],
  ])(
    "dev/137: a session that ended by %s, not finished, says what it waits for while it runs, and after it the line goes to the pick the server says waits",
    async (endedBy, phaseWords) => {
      api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE)] } as never);
      let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
      let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
      api.solveAttachmentStream.mockImplementationOnce(
        (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
          emit = onEvent;
          return new Promise((res) => {
            finish = res as (r: unknown) => void;
          }) as ReturnType<typeof api.solveAttachmentStream>;
        },
      );
      renderPlanAChat(() => ["branches", "points", "join"]);
      await waitFor(() => expect(planRow("perZip")).toBeInTheDocument());
      fireEvent.click(screen.getByText("solve-plan"));
      await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
      const waiting = [{ nodeId: "n-zips", kind: "dataset-selection", reason: "awaiting your dataset selection" }];
      act(() => {
        emit("solve_waiting", { pass: 1, waiting });
      });
      expect(screen.getByTestId("plan-solve-waiting")).toHaveTextContent("n-zips:dataset-selection");
      // The listing after it: the Builder's chat holds the loader's candidates.
      api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE, ["n-zips"])] } as never);
      await act(async () => {
        finish({
          attachmentId: "a1", executionId: "e1", results: {}, appliedContents: [],
          builderSession: { phase: "applied" },
          endedBy,
          waiting,
        } as never);
      });
      await waitFor(() =>
        expect(planWords()).toHaveTextContent(new RegExp(`^${phaseWords} · 3 left · Chicago ZIP boundaries needs a source$`)),
      );
      expect(screen.getByTestId("plan-solve-waiting")).toHaveTextContent("∅");
      expect(within(planLine()).getByRole("button", { name: "Show its sources" })).toBeEnabled();
      expect(within(planLine()).queryByRole("button", { name: /^(Solve|Retry)/ })).toBeNull();
    },
  );

  // What a session waited on the person for goes with it, however it ended:
  // its remedies that wait for a pick or a search too, which the plan line
  // read as a source wait after the loader was built. A key's remedy stays:
  // its Add key is the fix. Review of #1664's round 3.
  it.each(["complete", "budget", "stopped"])(
    "a session that ended by %s keeps no remedy that waits for a pick, and keeps a key's",
    async (endedBy) => {
      let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
      let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
      api.solveAttachmentStream.mockImplementationOnce(
        (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
          emit = onEvent;
          return new Promise((res) => {
            finish = res as (r: unknown) => void;
          }) as ReturnType<typeof api.solveAttachmentStream>;
        },
      );
      renderProvider();
      fireEvent.click(screen.getByText("solve"));
      await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
      act(() => {
        emit("node_result", {
          nodeId: "n9", status: "pending", reason: "awaiting your dataset selection: 3 candidates awaiting your selection",
          remedy: { kind: "dataset-selection", attachmentId: "att-df", nodeId: "n9", sourceWait: "pick" },
        });
        emit("node_result", {
          nodeId: "n8", status: "failed", error: "no key for api.example.org",
          remedy: { kind: "connection-key", host: "api.example.org" },
        });
      });
      expect(screen.getByTestId("solve-remedies")).toHaveTextContent(/^n9:dataset-selection\|n8:connection-key$/);
      await act(async () => {
        finish({
          attachmentId: "a1", executionId: "e1", results: {}, appliedContents: [],
          builderSession: { phase: "applied" },
          endedBy,
        } as never);
      });
      expect(screen.getByTestId("solve-remedies")).toHaveTextContent(/^n8:connection-key$/);
    },
  );

  it("dev/118: waves, written-not-executed pills and pending/skipped notices ride the stream and clear on done", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    act(() => {
      emit("solve_wave", { wave: 1, of: 2, nodeIds: ["n1", "v1"] });
      emit("node_started", { nodeId: "n1" });
      emit("node_result", { nodeId: "n1", status: "solved", verdict: "pass", content: "df" });
      emit("node_result", { nodeId: "v1", status: "solved", content: "{}",
        verification: { status: "not-executable", reason: "vis-vega has no code the sandbox could run; written, not executed" } });
      emit("solve_wave", { wave: 2, of: 2, nodeIds: ["n2"] });
      emit("node_result", { nodeId: "n2", status: "pending", reason: "the batch's time budget (45 min) was spent; Retry continues from here" });
    });
    expect(screen.getByTestId("solve-wave")).toHaveTextContent("2/2:n2");
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:verified|v1:written|n2:pending");
    expect(screen.getByTestId("solve-notices")).toHaveTextContent(
      "v1:vis-vega has no code the sandbox could run; written, not executed|n2:pending: the batch's time budget (45 min) was spent; Retry continues from here",
    );
    expect(screen.getByTestId("solve-errors")).toHaveTextContent("∅"); // notices are not errors
    await act(async () => {
      finish({ attachmentId: "a1", executionId: "e1", results: {}, appliedContents: [], builderSession: { phase: "applied" } });
    });
    expect(screen.getByTestId("solve-wave")).toHaveTextContent("∅"); // the wave clears with the overlay
    expect(screen.getByTestId("solve-notices")).not.toHaveTextContent("∅"); // notices stay until the next solve
  });

  it("overlays per-node progress, applies solved content live, and clears on done", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    // Typed as the stream's own resolution: `res` below is that promise's
    // resolve, so a bare `unknown` parameter is not assignable to it.
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void =
      () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    act(() => {
      emit("node_started", { nodeId: "n1" });
      emit("node_result", { nodeId: "n1", status: "solved", content: "print(9)" });
      emit("node_started", { nodeId: "n2" });
    });
    // The live overlay: n1 terminal, n2 in flight.
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:solved|n2:solving");
    // Solved content reached the canvas bridge AS the node finished.
    expect(events).toEqual([
      { kind: "node-content-applied", nodeId: "n1", content: "print(9)" },
    ]);
    await act(async () => {
      finish({
        attachmentId: "a1",
        executionId: "e1",
        results: { n1: { status: "solved" } },
        appliedContents: [{ nodeId: "n1", content: "print(9)" }],
        builderSession: { phase: "ready" },
      });
    });
    // Terminal: the overlay clears — the refetched session is the truth.
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("∅");
    expect(events).toHaveLength(1); // no double-apply from the done payload
  });

  it("solved content reaches the canvas with the name of the agent that wrote it", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise(() => undefined) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    act(() => {
      emit("node_started", { nodeId: "n1" });
      emit("node_result", { nodeId: "n1", status: "solved", content: "print(9)", agent: "Node Builder" });
    });
    expect(events).toEqual([
      { kind: "node-content-applied", nodeId: "n1", content: "print(9)", agent: "Node Builder" },
    ]);
  });



  // The batched dev check of 11-30 (ci-reports/batch-dev-1130/SUMMARY.md,
  // side finding 3): a node's validation runs the nodes upstream of it again,
  // and each of those runs comes as `node_executed` naming the node that ran.
  // The Solve line counted each one as a node at work. Only the node the
  // Solve works on is at work: a run it causes upstream leaves the node that
  // ran as it was, whether this Solve built it or never worked on it.
  it("an upstream run that a node's validation causes is no node at work: only the node the Solve works on is", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res as (r: unknown) => void;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    act(() => {
      emit("solve_wave", { wave: 1, of: 2, nodeIds: ["n1"] });
      emit("node_started", { nodeId: "n1" });
      emit("node_result", { nodeId: "n1", status: "solved", verdict: "pass", content: "df" });
      emit("solve_wave", { wave: 2, of: 2, nodeIds: ["n2"] });
      emit("node_started", { nodeId: "n2" });
      emit("node_round", { nodeId: "n2", round: 1 });
      // n2's slice runs n0, which this Solve never worked on, then n1, which
      // it built, then n2 itself.
      emit("node_executed", { nodeId: "n0", index: 0, total: 3 });
      emit("node_executed", { nodeId: "n1", index: 1, total: 3 });
      emit("node_executed", { nodeId: "n2", index: 2, total: 3 });
    });
    expect(screen.getByTestId("solve-progress")).toHaveTextContent(/^n1:verified\|n2:verifying$/);
    // What the Solve line counts as at work: the node the Solve works on alone.
    const runs = (screen.getByTestId("solve-progress").textContent ?? "").split("|").map((entry) => entry.split(":"));
    expect(runs.filter(([, run]) => AT_WORK_RUNS.has(run)).map(([nodeId]) => nodeId)).toEqual(["n2"]);
    // Its own failed round and the next one keep it at work, and the run of n1
    // that the next round causes leaves n1 built.
    act(() => {
      emit("node_verdict", { nodeId: "n2", verdict: "fail" });
      emit("node_round", { nodeId: "n2", round: 2 });
      emit("node_executed", { nodeId: "n1", index: 1, total: 3 });
      emit("node_executed", { nodeId: "n2", index: 2, total: 3 });
    });
    expect(screen.getByTestId("solve-progress")).toHaveTextContent(/^n1:verified\|n2:verifying$/);
    await act(async () => {
      finish({ attachmentId: "a1", executionId: "e1", results: {}, appliedContents: [], builderSession: { phase: "applied" } });
    });
  });

  it("runSimulation hands each validated node's landed code to the canvas bridge, marked landed (dev/67-9)", async () => {
    const first = { kind: "node-content-applied", nodeId: "n1", content: "print(1)", agent: "Node Builder" };
    const second = { kind: "node-content-applied", nodeId: "n2", content: "print(2)", agent: "Node Builder" };
    api.simulate.mockImplementation(
      async (_p: string, _a: string, _m: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        onEvent("stage", { action: "validate", ref: "a", label: "Load" });
        onEvent("change", { changeId: "c1", attachmentId: "a2", tool: "node.content.write", canvas: first });
        onEvent("action_result", { action: "validate", ref: "a", outcome: "pass", changeId: "c1" });
        onEvent("change", { changeId: "c2", attachmentId: "a3", tool: "node.content.write", canvas: second });
        return { status: "completed", mode: "auto" };
      },
    );
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("run-simulation"));
    });
    expect(events).toEqual([{ ...first, landed: true }, { ...second, landed: true }]);
  });

  it("runSimulation's other events reach no canvas: a failure pauses with nothing written", async () => {
    api.simulate.mockImplementation(
      async (_p: string, _a: string, _m: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        onEvent("stage", { action: "validate", ref: "a", label: "Load" });
        onEvent("action_result", { action: "validate", ref: "a", outcome: "fail" });
        return { status: "paused", mode: "auto", reason: { kind: "validation-failed", ref: "a", message: "m" } };
      },
    );
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("run-simulation"));
    });
    expect(events).toEqual([]);
  });

  it("cancelSolve posts the cancel endpoint for the attachment", async () => {
    api.cancelSolve.mockResolvedValue({ attachmentId: "a1", cancelRequested: true });
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("cancel-solve"));
    });
    expect(api.cancelSolve).toHaveBeenCalledWith("p1", "a1");
  });
});

describe("AgentAttachmentsProvider: a whole-plan Solve stopped on a pick holds nothing back once the loader is built (#1664)", () => {
  it("Stop a whole-plan Solve that waits on a pick, pick, the loader's row's Solve builds it: the rows below offer Solve, so does Solve this node, and the plan line names no source wait", async () => {
    // What the canvas holds: the loader's code comes with its row's Solve.
    let withCode = ["branches", "points", "join"];
    api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE)] } as never);
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementationOnce(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res as (r: unknown) => void;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    api.cancelSolve.mockResolvedValueOnce({ attachmentId: "a1", cancelRequested: true });
    // The pick ends the plan's wait for the loader, which goes on with the
    // loader's row's Solve (`continueWith: node`), as the server answers it.
    api.recordDatasetSelection.mockResolvedValueOnce({
      delegated: { status: "plan-waiting", attachmentId: "a1", nodeId: "n-zips", ref: "zips", running: null, continueWith: "node" },
    } as never);
    // The row's Solve lands the loader's code and its ledger says it built.
    api.validateNode.mockImplementationOnce(async () => {
      withCode = [...withCode, "zips"];
      api.listAttachments.mockResolvedValue({
        attachments: [planABuilder({ ...PLAN_A_AT_THE_PAUSE, zips: "validated" })],
      } as never);
      return { verdict: "pass" } as never;
    });

    renderPlanAChat(() => withCode);
    await waitFor(() => expect(planRow("perZip")).toBeInTheDocument());

    // The whole-plan Solve waits for the person's pick of the loader's source,
    // as its result for the loader says too (its remedy).
    fireEvent.click(screen.getByText("solve-plan"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    const waiting = [{ nodeId: "n-zips", kind: "dataset-selection", reason: "awaiting your dataset selection" }];
    act(() => {
      emit("solve_waiting", { pass: 1, waiting });
      emit("node_result", {
        nodeId: "n-zips",
        status: "pending",
        reason: "awaiting your dataset selection: 4 candidates awaiting your selection",
        remedy: { kind: "dataset-selection", attachmentId: "a-finder", nodeId: "n-zips", sourceWait: "pick" },
      });
    });
    // Stopped: the listing says the Builder's chat waits for the pick.
    api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE, ["n-zips"])] } as never);
    fireEvent.click(screen.getByText("stop"));
    await waitFor(() => expect(api.cancelSolve).toHaveBeenCalledWith("p1", "a1"));
    await act(async () => {
      finish({
        attachmentId: "a1", executionId: "e1", results: {}, appliedContents: [],
        builderSession: { phase: "applied" },
        endedBy: "stopped",
        waiting,
      } as never);
    });
    await waitFor(() => expect(planRow("zips")).toHaveAttribute("data-curio-row-view", "pick"));
    expect(within(planRow("perZip")).getByText("after Chicago ZIP boundaries")).toBeInTheDocument();
    expect(planWords()).toHaveTextContent(/^Stopped · 3 left · Chicago ZIP boundaries needs a source$/);

    // The pick, which the loader's row's Solve follows by itself.
    api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE)] } as never);
    fireEvent.click(screen.getByText("pick"));
    await waitFor(() => expect(api.validateNode).toHaveBeenCalledWith("p1", "a1", { ref: "zips" }, expect.any(Function)));
    await waitFor(() => expect(planRow("zips")).toHaveAttribute("data-curio-row-view", "done"));

    // Nothing below the built loader waits for it, and the plan line says no
    // source wait of it.
    expect(planRow("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(within(planRow("perZip")).getByRole("button", { name: "Solve node Branches per ZIP" })).toBeEnabled();
    expect(within(planRow("join")).queryByText("after Chicago ZIP boundaries")).toBeNull();
    expect(within(planRow("join")).getByRole("button", { name: "Run through node Branch in ZIP" })).toBeEnabled();
    expect(screen.getByTestId("solve-this-node")).toHaveTextContent("∅");
    expect(planWords()).toHaveTextContent(/^Stopped · 2 left$/);
    // Nor does the loader's own row, built, say the Solve's notice of its
    // wait for the pick. Review of #1664's final round, finding 3.
    expect(within(planRow("zips")).queryByText(/awaiting your dataset selection/)).toBeNull();
  });

  // A tab that re-attached to the whole-plan Solve, after a reload or as a
  // second tab, learns how it ended from its stream's end, as the tab that
  // started it does: the line reads the waits the server keeps in the words
  // of that end. Review of #1664's final round, finding 1.
  it("a whole-plan Solve this tab re-attached to, stopped on a pick, leaves the line on Show its sources, in the words of how it ended", async () => {
    api.listAttachments.mockResolvedValue({
      attachments: [
        { ...planABuilder(PLAN_A_AT_THE_PAUSE), liveJob: { executionId: "e7", kind: "solve-batch", status: "running", startedAt: 1 } },
      ],
    } as never);
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Record<string, unknown> | null) => void = () => undefined;
    api.attachJobStream.mockImplementationOnce(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res;
        });
      },
    );
    renderPlanAChat(() => ["branches", "points", "join"]);
    await waitFor(() => expect(planRow("perZip")).toBeInTheDocument());
    fireEvent.click(screen.getByText("open-plan-chat"));
    await waitFor(() => expect(api.attachJobStream).toHaveBeenCalledTimes(1));
    const waiting = [{ nodeId: "n-zips", kind: "dataset-selection", reason: "awaiting your dataset selection" }];
    act(() => {
      emit("solve_waiting", { pass: 2, waiting });
    });
    // Stopped from the tab that started it: the listing names no job any
    // more, and the Builder's chat holds the loader's candidates.
    api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE, ["n-zips"])] } as never);
    await act(async () => {
      finish({
        attachmentId: "a1", executionId: "e7", results: {}, appliedContents: [],
        builderSession: { phase: "applied" }, endedBy: "stopped", waiting,
      });
    });
    await waitFor(() =>
      expect(planWords()).toHaveTextContent(/^Stopped · 3 left · Chicago ZIP boundaries needs a source$/),
    );
    expect(within(planLine()).getByRole("button", { name: "Show its sources" })).toBeEnabled();
    expect(within(planLine()).queryByRole("button", { name: /^(Solve|Retry)/ })).toBeNull();
  });

  // A whole-plan Solve that waits for another search, the loader's Dataset
  // Finder having found no usable source: once it ended, the server's listing
  // names that wait (`waitsForSearch`), as it names a pick's (`waitsForYou`),
  // and the line and the loader's row go to it. No whole-plan Solve writes
  // the ledger's `awaiting-search`. Review of #1664's final round, finding 2.
  it("a whole-plan Solve stopped on a loader whose Finder found nothing leaves the line on Open its Dataset Finder, read off the listing", async () => {
    api.listAttachments.mockResolvedValue({ attachments: [planABuilder(PLAN_A_AT_THE_PAUSE)] } as never);
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementationOnce(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res as (r: unknown) => void;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderPlanAChat(() => ["branches", "points", "join"]);
    await waitFor(() => expect(planRow("perZip")).toBeInTheDocument());
    fireEvent.click(screen.getByText("solve-plan"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    const waiting = [{
      nodeId: "n-zips", kind: "dataset-selection", sourceWait: "search",
      reason: "awaiting a source: its Dataset Finder found no usable source",
    }];
    act(() => {
      emit("solve_waiting", { pass: 1, waiting });
    });
    // Stopped: the listing names the loader's wait for another search.
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...planABuilder(PLAN_A_AT_THE_PAUSE), waitsForSearch: ["n-zips"] }],
    } as never);
    await act(async () => {
      finish({
        attachmentId: "a1", executionId: "e1", results: {}, appliedContents: [],
        builderSession: { phase: "applied" }, endedBy: "stopped", waiting,
      } as never);
    });
    await waitFor(() =>
      expect(planWords()).toHaveTextContent(
        /^Stopped · 3 left · Chicago ZIP boundaries needs a source: ask its Dataset Finder for another search$/,
      ),
    );
    expect(within(planLine()).getByRole("button", { name: "Open its Dataset Finder" })).toBeEnabled();
    expect(within(planLine()).queryByRole("button", { name: /^(Solve|Retry)/ })).toBeNull();
    expect(planRow("zips")).toHaveAttribute("data-curio-row-view", "search");
  });
});

describe("AgentAttachmentsProvider run status (memo dev/80)", () => {
  it("a send flips running → done with duration and Actual usage", async () => {
    let release: () => void = () => undefined;
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta) => {
      onDelta("fre");
      await new Promise<void>((r) => {
        release = r;
      });
      onDelta("sh");
      return {
        reply: "fresh",
        executionId: "e1",
        usage: { inputTokens: 7, outputTokens: 9 },
        durationMs: 1234,
      };
    });
    renderProvider();
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("run-status")).toHaveTextContent(/^running/),
    );
    await act(async () => release());
    await waitFor(() =>
      expect(screen.getByTestId("run-status")).toHaveTextContent("done:ms:7/9:∅"),
    );
  });

  it("interim usage events feed liveUsage while running, dropped on finalize", async () => {
    let release: () => void = () => undefined;
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onDelta("fre");
      onEvent?.("usage", { usage: { inputTokens: 3, outputTokens: 4 } });
      await new Promise<void>((r) => {
        release = r;
      });
      return {
        reply: "fresh",
        executionId: "e1",
        usage: { inputTokens: 7, outputTokens: 9 },
      };
    });
    renderProvider();
    fireEvent.click(screen.getByText("send"));
    await waitFor(() =>
      expect(screen.getByTestId("run-status")).toHaveTextContent("running:∅:∅:3/4"),
    );
    await act(async () => release());
    // Finalize replaces the entry: the persisted usage is the truth, no
    // interim leftovers to double-count.
    await waitFor(() =>
      expect(screen.getByTestId("run-status")).toHaveTextContent("done:ms:7/9:∅"),
    );
  });

  it("a broken stream whose ask cannot be followed finalizes to error", async () => {
    api.runAttachmentStream.mockRejectedValue(new Error("stream broke"));
    api.followTurn.mockRejectedValue(Object.assign(new Error("no such ask for this attachment"), { status: 404 }));
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    expect(api.followTurn).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("run-status")).toHaveTextContent("error:ms:∅:∅");
  });

  it("a followed ask still finalizes done", async () => {
    api.runAttachmentStream.mockRejectedValue(new Error("stream broke"));
    api.followTurn.mockImplementation(
      followed(runningView("e2"), {
        seq: 3,
        event: "done",
        data: { reply: "fresh", executionId: "e2", usage: { inputTokens: 1, outputTokens: 2 }, durationMs: 55 },
      }),
    );
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    expect(screen.getByTestId("run-status")).toHaveTextContent("done:ms:1/2:∅");
  });

  it("clearConversation drops the run status with the transcript", async () => {
    renderProvider();
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    expect(screen.getByTestId("run-status")).toHaveTextContent(/^done/);
    await act(async () => {
      fireEvent.click(screen.getByText("clear"));
    });
    expect(screen.getByTestId("run-status")).toHaveTextContent("∅");
  });

  it("never commits the finalized (execution-carrying) turn before the done status", async () => {
    // The dev/80 ordering guarantee: the render commit that first contains
    // the finalized turn (its execution record landed) already reports the
    // finished status — no frame shows the final message beside "running".
    const snapshots: Array<{ hasExecution: boolean; phase: string }> = [];
    const Recorder: React.FC = () => {
      const ctx = useAgentAttachmentsContext();
      if (!ctx) return null;
      const turns = ctx.transcripts["a1"] ?? [];
      const last = turns[turns.length - 1];
      snapshots.push({
        hasExecution: Boolean(last && last.role === "agent" && last.execution),
        phase: ctx.runStatus["a1"]?.phase ?? "none",
      });
      return <button onClick={() => void ctx.sendMessage("a1", "hi")}>send-rec</button>;
    };
    render(
      <AgentAttachmentsProvider>
        <Recorder />
      </AgentAttachmentsProvider>,
    );
    await act(async () => {
      fireEvent.click(screen.getByText("send-rec"));
    });
    expect(snapshots.some((s) => s.hasExecution)).toBe(true);
    expect(snapshots.filter((s) => s.hasExecution && s.phase !== "done")).toEqual([]);
  });
});


describe("AgentAttachmentsProvider — dev/115 verified Solve as a background job", () => {
  it("the verified loop's stream events drive the pills: generating → verifying → verified", async () => {
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res;
        }) as ReturnType<typeof api.solveAttachmentStream>;
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());
    act(() => {
      emit("node_started", { nodeId: "n1" });
      emit("node_round", { nodeId: "n1", round: 1 });
    });
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:generating");
    act(() => emit("node_executed", { nodeId: "n1", index: 0, total: 1 }));
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:verifying");
    act(() => emit("node_verdict", { nodeId: "n1", round: 1, verdict: "fail" }));
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:fixing");
    act(() => {
      emit("node_verdict", { nodeId: "n1", round: 2, verdict: "pass" });
      emit("node_result", { nodeId: "n1", status: "solved", verdict: "pass", content: "df" });
    });
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:verified");
    await act(async () => {
      finish({ attachmentId: "a1", executionId: "e1", results: { n1: { status: "solved", verdict: "pass" } },
               appliedContents: [{ nodeId: "n1", content: "df" }], builderSession: { phase: "ready" } });
    });
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("∅");
  });

  it("opening a chat whose attachment carries a running job re-attaches once and refreshes on done", async () => {
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, liveJob: { executionId: "e9", kind: "solve-batch", status: "running", startedAt: 1 } }],
    });
    let finish: (r: Record<string, unknown> | null) => void = () => undefined;
    api.attachJobStream.mockImplementation(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        onEvent("job", { executionId: "e9", kind: "solve-batch", status: "running" });
        onEvent("solve_started", { executionId: "e9", targets: ["n1"] });
        // The batch starts the node it works on before its runs, as its
        // stream replays it: a run of a node it has not started is a run
        // upstream of the one it works on (step 5.24), which is not at work.
        onEvent("node_started", { nodeId: "n1" });
        onEvent("node_executed", { nodeId: "n1", index: 0, total: 1 });
        return new Promise((res) => {
          finish = res;
        });
      },
    );
    renderProvider();
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(api.attachJobStream).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:verifying");
    // Re-opening does not attach twice to the same execution.
    fireEvent.click(screen.getByText("close"));
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("selected")).toHaveTextContent("a1"));
    expect(api.attachJobStream).toHaveBeenCalledTimes(1);
    const sessionCalls = api.getSession.mock.calls.length;
    await act(async () => {
      finish({ attachmentId: "a1", executionId: "e9", results: {}, appliedContents: [], builderSession: { phase: "ready" } });
    });
    // The session and the listing refresh once the job finished.
    await waitFor(() => expect(api.getSession.mock.calls.length).toBeGreaterThan(sessionCalls));
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("∅");
  });

  // A whole-plan Solve this tab re-attached to, after a reload, ends as one
  // it started does: what it waited for goes with it, however it ended.
  // Review of #1664's round 2, finding 2.
  it("a whole-plan Solve re-attached to says what it waits for while it runs, and nothing once it ended", async () => {
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, liveJob: { executionId: "e8", kind: "solve-batch", status: "running", startedAt: 1 } }],
    });
    let emit: (name: string, payload: Record<string, unknown>) => void = () => undefined;
    let finish: (r: Record<string, unknown> | null) => void = () => undefined;
    api.attachJobStream.mockImplementationOnce(
      (_p: string, _a: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        emit = onEvent;
        return new Promise((res) => {
          finish = res;
        });
      },
    );
    renderProvider();
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(api.attachJobStream).toHaveBeenCalledTimes(1));
    act(() => {
      emit("solve_waiting", {
        pass: 2,
        waiting: [{ nodeId: "n9", kind: "dataset-selection", reason: "awaiting your selection" }],
      });
    });
    expect(screen.getByTestId("solve-waiting")).toHaveTextContent("n9:dataset-selection");
    // Stopped from another tab: the listing names no job any more.
    api.listAttachments.mockResolvedValue({ attachments: [attachment] });
    await act(async () => {
      finish({
        attachmentId: "a1", executionId: "e8", results: {}, appliedContents: [],
        builderSession: { phase: "applied" }, endedBy: "stopped",
      });
    });
    await waitFor(() => expect(screen.getByTestId("solve-waiting")).toHaveTextContent("∅"));
  });

  it("solveNode narrates the rounds and clears on done", async () => {
    let finish: (r: Record<string, unknown>) => void = () => undefined;
    api.solveNodeStream.mockImplementation(
      (_p: string, _a: string, _n: string, onEvent: (n: string, pl: Record<string, unknown>) => void) => {
        onEvent("solve_node_started", { nodeId: "n1", hasContent: true });
        onEvent("generation_round", { round: 1 });
        onEvent("round_verdict", { round: 1, verdict: "fail" });
        onEvent("generation_round", { round: 2 });
        return new Promise((res) => {
          finish = res;
        });
      },
    );
    renderProvider();
    fireEvent.click(screen.getByText("solve-node"));
    await waitFor(() => expect(api.solveNodeStream).toHaveBeenCalledWith("p1", "a1", "n1", expect.any(Function)));
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent("Round 2: generating a fix…");
    await act(async () => {
      finish({ nodeId: "n1", verdict: "pass", rounds: 2, proposalId: "p2" });
    });
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent("∅");
    expect(api.getSession).toHaveBeenCalled();
  });
});

/**
 * A node an agent's run reaches downloads what it reads on its first use
 * before it runs, SAM 3's 3.4 GB of weights among them. The run says how far
 * that has come (`node_download`, an empty message once it is over), and the
 * line that narrates the node's run says it, as the canvas says a run's
 * step_progress on the node.
 */
describe("AgentAttachmentsProvider: an agent's run says how far a node's downloads on first use have come", () => {
  const MESSAGE = "Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)";
  type OnEvent = (name: string, payload: Record<string, unknown>) => void;

  it("solveNode narrates them, then the run in the sandbox once they are over", async () => {
    let emit: OnEvent = () => undefined;
    let finish: (r: Record<string, unknown>) => void = () => undefined;
    api.solveNodeStream.mockImplementation((_p: string, _a: string, _n: string, onEvent: OnEvent) => {
      emit = onEvent;
      return new Promise((res) => {
        finish = res;
      });
    });
    renderProvider();
    fireEvent.click(screen.getByText("solve-node"));
    await waitFor(() => expect(api.solveNodeStream).toHaveBeenCalled());

    act(() => {
      emit("generation_round", { round: 1 });
      emit("node_executed", { nodeId: "n1", index: 0, total: 1 });
      emit("node_download", { nodeId: "n1", message: MESSAGE, done: 1210000000, total: 3440000000 });
    });
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent(MESSAGE);
    act(() => emit("node_download", { nodeId: "n1", message: "" }));
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent("Running in the sandbox…");

    await act(async () => {
      finish({ nodeId: "n1", verdict: "pass", rounds: 1 });
    });
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent("∅");
  });

  it("a re-attached node's Solve narrates them too", async () => {
    let emit: OnEvent = () => undefined;
    let finish: (r: Record<string, unknown> | null) => void = () => undefined;
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, liveJob: { executionId: "e7", kind: "solve-node", status: "running", startedAt: 1 } }],
    });
    api.attachJobStream.mockImplementation((_p: string, _a: string, onEvent: OnEvent) => {
      emit = onEvent;
      return new Promise((res) => {
        finish = res;
      });
    });
    renderProvider();
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(api.attachJobStream).toHaveBeenCalledTimes(1));

    act(() => {
      emit("node_executed", { nodeId: "n1", index: 0, total: 1 });
      emit("node_download", { nodeId: "n1", message: MESSAGE });
    });
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent(MESSAGE);
    act(() => emit("node_download", { nodeId: "n1", message: "" }));
    expect(screen.getByTestId("solve-node-activity")).toHaveTextContent("running in the sandbox…");

    await act(async () => {
      finish(null);
    });
  });

  it("a plan's Solve says them under its pills, the node's pill still verifying, until they are over", async () => {
    let emit: OnEvent = () => undefined;
    let finish: (r: Awaited<ReturnType<typeof api.solveAttachmentStream>>) => void = () => undefined;
    api.solveAttachmentStream.mockImplementation((_p: string, _a: string, onEvent: OnEvent) => {
      emit = onEvent;
      return new Promise((res) => {
        finish = res;
      }) as ReturnType<typeof api.solveAttachmentStream>;
    });
    renderProvider();
    fireEvent.click(screen.getByText("solve"));
    await waitFor(() => expect(api.solveAttachmentStream).toHaveBeenCalled());

    act(() => {
      emit("node_started", { nodeId: "n1" });
      emit("node_executed", { nodeId: "n1", index: 0, total: 1 });
      emit("node_download", { nodeId: "n1", message: MESSAGE, done: 1210000000, total: 3440000000 });
    });
    expect(screen.getByTestId("solve-notices")).toHaveTextContent(`n1:${MESSAGE}`);
    expect(screen.getByTestId("solve-progress")).toHaveTextContent("n1:verifying");
    act(() => emit("node_download", { nodeId: "n1", message: "" }));
    expect(screen.getByTestId("solve-notices")).toHaveTextContent("∅");

    await act(async () => {
      finish({ attachmentId: "a1", executionId: "e1", results: { n1: { status: "solved", verdict: "pass" } },
               appliedContents: [], builderSession: { phase: "ready" } });
    });
  });

  it("Build & validate narrates them, then the upstream run again", async () => {
    let emit: OnEvent = () => undefined;
    let finish: (r: Record<string, unknown>) => void = () => undefined;
    api.simulate.mockImplementation((_p: string, _a: string, _m: string, onEvent: OnEvent) => {
      emit = onEvent;
      return new Promise((res) => {
        finish = res;
      });
    });
    renderProvider();
    fireEvent.click(screen.getByText("run-simulation"));
    await waitFor(() => expect(api.simulate).toHaveBeenCalled());

    act(() => {
      emit("node_executed", { nodeId: "n1", index: 0, total: 2 });
      emit("node_download", { nodeId: "n1", message: MESSAGE });
    });
    expect(screen.getByTestId("simulation-activity")).toHaveTextContent(MESSAGE);
    act(() => emit("node_download", { nodeId: "n1", message: "" }));
    expect(screen.getByTestId("simulation-activity")).toHaveTextContent("executing upstream 1/2");

    await act(async () => {
      finish({ status: "completed", mode: "auto" });
    });
    expect(screen.getByTestId("simulation-activity")).toHaveTextContent("∅");
  });
});

/** A turn that hands work to another agent may attach that agent for it: on
 * a tab no room holds, which hears nothing of the room, the listing is read
 * again when the turn ends, even when the chat is titled and the turn landed
 * no change, so the agent the delegation attached shows then. */
describe("AgentAttachmentsProvider after a turn that hands work to another agent", () => {
  it("reads the listing again when the turn ends, so the agent it attached shows", async () => {
    api.listAttachments.mockResolvedValue({
      attachments: [{ ...attachment, title: "Already Titled" }],
    });
    api.runAttachmentStream.mockImplementation(async (_p, _a, _m, onDelta, onEvent) => {
      onEvent?.("delegate_requested", { capability: "node.build" });
      onEvent?.("delegate_result", { capability: "node.build", name: "Node Builder", status: "ok" });
      onDelta("built");
      return { reply: "built", executionId: "e2", usage: { inputTokens: 7, outputTokens: 9 } };
    });
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("titles")).toHaveTextContent("Already Titled"));
    fireEvent.click(screen.getByText("open"));
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("old-q"));
    const before = api.listAttachments.mock.calls.length;
    // The delegation attached the Node Builder for its work.
    api.listAttachments.mockResolvedValue({
      attachments: [
        { ...attachment, title: "Already Titled" },
        { ...attachment, attachmentId: "a2", title: "Built for the chat" },
      ],
    });
    await act(async () => {
      fireEvent.click(screen.getByText("send"));
    });
    await waitFor(() => expect(screen.getByTestId("turns")).toHaveTextContent("agent:built"));
    await waitFor(() => expect(screen.getByTestId("titles")).toHaveTextContent("Already Titled,Built for the chat"));
    expect(api.listAttachments.mock.calls.length).toBe(before + 1);
  });
});
