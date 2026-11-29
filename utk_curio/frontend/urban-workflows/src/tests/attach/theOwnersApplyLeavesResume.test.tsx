import React from "react";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

/**
 * Step 5.6 of the agent chat plan, found by #1652's dev check: after the
 * owner's Apply of an invited editor's pick, the plan line read "Planned · 4
 * nodes, 4 to solve" with no Resume, though the pick had told him to press
 * Resume in the Dataflow Builder's chat. The server keeps the pause through
 * her Apply now, saying the source was added. Her Apply starts no run in any
 * tab: a click on the Resume the line holds builds the loader. A direct pick
 * goes on from the tab that picked, as before, and a start the plan refuses
 * is said in a toast, whatever the refusal's words.
 */

const mockPlayAllNodes = jest.fn();
/** The canvas's loader and the node after it, by the names their headers show. */
const mockNodes = [
  { id: "n1", position: { x: 0, y: 0 }, data: { nodeId: "n1", title: "Load boundaries" } },
  { id: "n2", position: { x: 0, y: 0 }, data: { nodeId: "n2", title: "Stats" } },
];
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ projectId: "p1", dataflowDoc: null, playAllNodes: mockPlayAllNodes, nodes: mockNodes }),
}));
jest.mock("../../services/packages/packagesApi", () => ({ packagesApi: {} }));
jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: {
    listAttachments: jest.fn(),
    getSession: jest.fn(),
    followTurn: jest.fn(),
    recordDatasetSelection: jest.fn(),
    simulate: jest.fn(),
    validateNode: jest.fn(),
    solveNodeStream: jest.fn(),
    solveAttachmentStream: jest.fn(),
    runNode: jest.fn(),
  },
}));

import { AgentBuilderStrip } from "../../components/agents/attach/AgentBuilderStrip";
import { agentsApi, type AgentAttachment } from "../../services/agents";
import { AgentAttachmentsProvider, useAgentAttachmentsContext } from "../../providers/agents";
import { ToastProvider } from "../../providers/ToastProvider";
import { UserContext, type UserProviderProps } from "../../providers/userContext";

const api = agentsApi as jest.Mocked<typeof agentsApi>;

/** The dataflow's owner and the editor who picked, by account id. */
const ALICE = 1;
const BOB = 2;

function signedInAs(id: number): UserProviderProps {
  return {
    user: { id, username: `user${id}`, name: `User ${id}` } as UserProviderProps["user"],
    loading: false,
    isAuthenticated: true,
    enableUserAuth: true,
    skipProjectPage: false,
    allowGuest: false,
    sharedGuestUsername: "guest_shared",
    isSharedGuest: false,
    signup: async () => null,
    signin: async () => null,
    signinGuest: async () => null,
    signout: async () => {},
    updateProfile: async () => {},
    updateTokens: async () => {},
    saveUserType: async () => {},
    logout: () => {},
  };
}

/** What the server's pause says once the owner added the loader's source. */
const ADDED = "the source of Load boundaries was added: press Resume to build it";

const base = {
  sessionId: "s1",
  revision: 1,
  hooks: [],
  intent: null,
  intentEdited: false,
  title: null,
  titleEdited: false,
};

/** The Dataflow Builder as the listing gives it once the owner applied the
 *  editor's request: the loader placed again, the pause standing. */
const afterHerApply = (): AgentAttachment =>
  ({
    ...base,
    attachmentId: "dfb",
    coord: "agent.curio.dataflow-builder@1",
    target: { kind: "canvas" },
    name: "Dataflow Builder",
    category: "canvas",
    capabilities: ["dataflow.orchestrate"],
    builderSession: {
      phase: "applied",
      appliedPlanId: "pp1",
      planProposalId: "pp1",
      nodeStates: { load: "created", stats: "created" },
      nodeIds: { load: "n1", stats: "n2" },
      pauseReason: {
        kind: "awaiting-source",
        message: ADDED,
        nodes: [{ ref: "load", nodeId: "n1", attachmentId: "att-df", added: true }],
      },
    },
    planProposal: {
      proposalId: "pp1",
      tool: "dataflow.plan.write",
      nodeId: "",
      summary: "Plan · 2 nodes, 1 edge",
      status: "applied",
      appliedRefs: ["load", "stats"],
      nodeIds: { load: "n1", stats: "n2" },
    },
  }) as unknown as AgentAttachment;

/** The loader's Dataset Finder, whose record the owner's Apply resolved. */
const FINDER = {
  ...base,
  attachmentId: "att-df",
  sessionId: "s2",
  coord: "agent.curio.dataset-finder@1",
  target: { kind: "node", targetId: "n1" },
  name: "Dataset Finder",
  category: "data",
  capabilities: ["dataset.discover", "dataset.select"],
  sourceRecord: { status: "resolved", recordedAt: "2026-11-28T04:11:41+00:00" },
} as unknown as AgentAttachment;

const Harness: React.FC = () => {
  const ctx = useAgentAttachmentsContext();
  if (!ctx) return null;
  return (
    <div>
      <button onClick={() => void ctx.reload()}>reload</button>
      <button
        onClick={() => void ctx.recordDatasetSelection("att-df", [{ lane: "catalog", key: "imported.peaks" }]).catch(() => undefined)}
      >
        pick
      </button>
    </div>
  );
};

/** One tab of the dataflow, signed in as the account *id*, with the toasts it shows. */
function renderTab(id: number) {
  return render(
    <UserContext.Provider value={signedInAs(id)}>
      <ToastProvider>
        <AgentAttachmentsProvider>
          <Harness />
        </AgentAttachmentsProvider>
      </ToastProvider>
    </UserContext.Provider>,
  );
}

/** Lets the provider's chains of promises run out. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/** The runs a tab started: Build & validate or Step, a row's Solve, Solve
 *  this node, a Solve batch, a run through a node. */
const runsStarted = () =>
  [api.simulate, api.validateNode, api.solveNodeStream, api.solveAttachmentStream, api.runNode]
    .reduce((count, run) => count + run.mock.calls.length, 0);

beforeEach(() => {
  jest.clearAllMocks();
  api.listAttachments.mockResolvedValue({ attachments: [afterHerApply(), FINDER] });
  api.getSession.mockImplementation(async (_pid: string, attachmentId: string) => ({
    attachmentId, sessionId: attachmentId === "dfb" ? "s1" : "s2", turns: [],
  }));
  api.followTurn.mockRejectedValue(Object.assign(new Error("no such ask"), { status: 404 }));
  api.simulate.mockResolvedValue({ status: "completed" });
  api.validateNode.mockResolvedValue({ verdict: "pass" });
});

describe("after the owner's Apply, the plan line holds the Resume the pick named", () => {
  it("says the source was added, and one click on Resume goes on with Build & validate", async () => {
    const onSimulate = jest.fn().mockResolvedValue({ status: "completed" });
    render(<AgentBuilderStrip attachment={afterHerApply()} onSolve={jest.fn()} onSimulate={onSimulate} />);
    expect(screen.getByText("Paused")).toBeInTheDocument();
    // The line says the pause's added source in its own words (step 7.1's
    // line), and holds the Resume the server's words name, which its tooltip
    // keeps whole.
    const line = document.querySelector("[data-curio-plan-words]");
    expect(line).toHaveTextContent(/^Paused · the source of Load boundaries was added$/);
    expect(line).toHaveAttribute("data-tooltip", ADDED);
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(onSimulate).toHaveBeenCalledWith("auto"));
    expect(onSimulate).toHaveBeenCalledTimes(1);
  });

  it("starts no run in a tab that reads the listing her Apply left, nor after its reload", async () => {
    // The editor's tab and the owner's, each opened on that listing.
    renderTab(BOB);
    renderTab(ALICE);
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalledTimes(2));
    for (const reload of screen.getAllByText("reload")) fireEvent.click(reload);
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalledTimes(4));
    await settle();
    expect(runsStarted()).toBe(0);
  });
});

describe("a direct pick goes on from the tab that picked, and says a start the plan refused", () => {
  const busy = "a simulation is already running for this attachment";

  it.each([
    ["as the server answers it", { error: busy }],
    ["with the busy word an earlier head of this PR's server sent", { error: busy, busy: true }],
  ])("says the refusal in a toast, %s", async (_how, body) => {
    api.recordDatasetSelection.mockResolvedValue({
      attachmentId: "att-df",
      nodeId: "n1",
      status: "resolved",
      picks: [],
      delegated: { status: "plan-waiting", attachmentId: "dfb", nodeId: "n1", ref: "load", continueWith: "build", running: null },
    });
    api.simulate.mockRejectedValue(Object.assign(new Error(busy), { status: 409, body }));
    renderTab(ALICE);
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    fireEvent.click(screen.getByText("pick"));
    expect(await screen.findByText(`The plan could not go on with the source: ${busy}`)).toBeInTheDocument();
    expect(api.simulate).toHaveBeenCalledTimes(1);
    expect(api.simulate).toHaveBeenCalledWith("p1", "dfb", "auto", expect.any(Function));
  });
});
