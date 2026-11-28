import React from "react";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

/**
 * Step 5.6 of the agent chat plan, found by #1652's dev check: the owner's
 * Apply of an invited editor's pick ended the wait of the plan the pick
 * waited on and started nothing, so nothing built the loader. Now the plan
 * goes on as a direct pick's does: the listing's record of the pick says who
 * picked and how the plan goes on (`goesOn`, the answer a direct pick gives),
 * his tab takes it once (`claimGoesOn`) and goes on through the pick's own
 * switch. The owner's tab never does: her Apply approves adding the dataset,
 * not spending a build.
 */

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ projectId: "p1", dataflowDoc: null }),
}));
jest.mock("../../services/packages/packagesApi", () => ({ packagesApi: {} }));
jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: {
    listAttachments: jest.fn(),
    getSession: jest.fn(),
    followTurn: jest.fn(),
    recordDatasetSelection: jest.fn(),
    claimGoesOn: jest.fn(),
    simulate: jest.fn(),
    validateNode: jest.fn(),
  },
}));

import { agentsApi, type AgentAttachment } from "../../services/agents";
import { AgentAttachmentsProvider, useAgentAttachmentsContext } from "../../providers/agents";
import { ToastProvider } from "../../providers/ToastProvider";
import { UserContext, type UserProviderProps } from "../../providers/userContext";

const api = agentsApi as unknown as jest.Mocked<typeof agentsApi> & { claimGoesOn: jest.Mock };

/** The editor who picked, and the dataflow's owner, by account id. */
const BOB = 2;
const ALICE = 1;

const base = {
  sessionId: "s1",
  revision: 1,
  hooks: [],
  intent: null,
  intentEdited: false,
  title: null,
  titleEdited: false,
};
const BUILDER = {
  ...base,
  attachmentId: "dfb",
  coord: "agent.curio.dataflow-builder@1",
  target: { kind: "canvas" },
  name: "Dataflow Builder",
  category: "canvas",
  capabilities: ["dataflow.orchestrate"],
} as AgentAttachment;

/** How the plan goes on, as a direct pick's answer says it. */
function goesOn(continueWith: "build" | "step" | "node") {
  return { status: "plan-waiting", attachmentId: "dfb", nodeId: "n1", ref: "load", continueWith, running: null };
}

/** The loader's Dataset Finder, whose record says Bob's pick resolved once the
 * owner added the dataset, and how the plan goes on. */
function finder(continueWith: "build" | "step" | "node" = "build") {
  return {
    ...base,
    attachmentId: "att-df",
    sessionId: "s2",
    coord: "agent.curio.dataset-finder@1",
    target: { kind: "node", targetId: "n1" },
    name: "Dataset Finder",
    category: "data",
    capabilities: ["dataset.discover", "dataset.select"],
    sourceRecord: {
      status: "resolved",
      recordedAt: "2026-11-28T04:11:41+00:00",
      pickedBy: String(BOB),
      goesOn: goesOn(continueWith),
    },
  } as AgentAttachment;
}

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

const Harness: React.FC = () => {
  const ctx = useAgentAttachmentsContext();
  if (!ctx) return null;
  return <button onClick={() => void ctx.reload()}>reload</button>;
};

/** The tab of the account *id*, with the toasts it shows when *toasts*. */
function renderAs(id: number, toasts = false) {
  const tab = (
    <UserContext.Provider value={signedInAs(id)}>
      <AgentAttachmentsProvider>
        <Harness />
      </AgentAttachmentsProvider>
    </UserContext.Provider>
  );
  return render(toasts ? <ToastProvider>{tab}</ToastProvider> : tab);
}

/** Lets the provider's chains of promises run out. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  api.listAttachments.mockResolvedValue({ attachments: [BUILDER, finder()] });
  api.getSession.mockImplementation(async (_pid: string, attachmentId: string) => ({
    attachmentId, sessionId: attachmentId === "dfb" ? "s1" : "s2", turns: [],
  }));
  api.followTurn.mockRejectedValue(Object.assign(new Error("no such ask"), { status: 404 }));
  api.simulate.mockResolvedValue({ status: "completed" });
  api.validateNode.mockResolvedValue({ verdict: "pass" });
  api.claimGoesOn.mockResolvedValue({ delegated: goesOn("build") });
});

describe("once the owner added the dataset an editor picked, the plan goes on from his tab", () => {
  it("takes the go-on once and goes on with Build & validate, as a direct pick does", async () => {
    renderAs(BOB);
    await waitFor(() => expect(api.claimGoesOn).toHaveBeenCalledWith("p1", "att-df"));
    await waitFor(() => expect(api.simulate).toHaveBeenCalledWith("p1", "dfb", "auto", expect.any(Function)));
    // The listing again, read before the server dropped the go-on: not twice.
    // (Build & validate reads the listing too, so the reads are counted from here.)
    const reads = api.listAttachments.mock.calls.length;
    fireEvent.click(screen.getByText("reload"));
    await waitFor(() => expect(api.listAttachments.mock.calls.length).toBeGreaterThan(reads));
    await settle();
    expect(api.claimGoesOn).toHaveBeenCalledTimes(1);
    expect(api.simulate).toHaveBeenCalledTimes(1);
    expect(api.validateNode).not.toHaveBeenCalled();
  });

  it("goes on with one Step when a Step left the loader waiting", async () => {
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, finder("step")] });
    // The server answers the go-on once: the Step it starts acts on the
    // loader, and takes it off the record.
    let asks = 0;
    api.claimGoesOn.mockImplementation(async () => (++asks === 1 ? { delegated: goesOn("step") } : { delegated: null }));
    renderAs(BOB);
    await waitFor(() => expect(api.simulate).toHaveBeenCalledWith("p1", "dfb", "step", expect.any(Function)));
    expect(api.simulate).toHaveBeenCalledTimes(1);
  });

  it("the owner's tab takes nothing and runs nothing", async () => {
    renderAs(ALICE);
    await waitFor(() => expect(api.listAttachments).toHaveBeenCalled());
    await settle();
    expect(api.claimGoesOn).not.toHaveBeenCalled();
    expect(api.simulate).not.toHaveBeenCalled();
    expect(api.validateNode).not.toHaveBeenCalled();
  });

  it("asks again when another tab of his took it moments ago, and goes on once it is his", async () => {
    // A tab reloaded after it took the go-on, before it started the build:
    // the server keeps the go-on and tells the next tab when to ask again.
    let asks = 0;
    api.claimGoesOn.mockImplementation(async () =>
      ++asks === 1 ? { delegated: null, retryAfterS: 0.05 } : { delegated: goesOn("build") },
    );
    renderAs(BOB);
    await waitFor(() => expect(api.claimGoesOn).toHaveBeenCalledTimes(2), { timeout: 3000 });
    await waitFor(() => expect(api.simulate).toHaveBeenCalledWith("p1", "dfb", "auto", expect.any(Function)));
    expect(api.simulate).toHaveBeenCalledTimes(1);
  });

  it("goes on with two loaders' row Solves one after the other", async () => {
    // One Apply ended picks on two loaders that each paused in their own
    // row's Solve. A plan runs one validation at a time, so the server tells
    // the tab to ask for the second again, once the first had its turn.
    const other = {
      ...finder("node"),
      attachmentId: "att-df2",
      target: { kind: "node", targetId: "n2" },
      sourceRecord: {
        status: "resolved",
        recordedAt: "2026-11-28T04:11:42+00:00",
        pickedBy: String(BOB),
        goesOn: { ...goesOn("node"), nodeId: "n2", ref: "load2" },
      },
    } as AgentAttachment;
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, finder("node"), other] });
    let asks = 0;
    api.claimGoesOn.mockImplementation(async (_projectId: string, attachmentId: string) =>
      attachmentId === "att-df"
        ? { delegated: goesOn("node") }
        : ++asks === 1
          ? { delegated: null, retryAfterS: 0.05 }
          : { delegated: { ...goesOn("node"), nodeId: "n2", ref: "load2" } },
    );
    renderAs(BOB);
    await waitFor(() => expect(api.validateNode).toHaveBeenCalledTimes(2), { timeout: 3000 });
    expect(api.validateNode.mock.calls.map((call) => call[2])).toEqual([{ ref: "load" }, { ref: "load2" }]);
    expect(api.simulate).not.toHaveBeenCalled();
  });

  it("says a start the server refused, gives the go-on back, and offers the run's own button", async () => {
    // The go-on goes with this answer: no later tab of his starts the run
    // with no click. The toast's button starts it again, as the plan line's.
    const refused = "a simulation is already running for this attachment";
    api.simulate.mockRejectedValue(new Error(refused));
    renderAs(BOB, true);
    const again = await screen.findByRole("button", { name: "Build & validate plan" }, { timeout: 3000 });
    await waitFor(() => expect(api.claimGoesOn).toHaveBeenCalledWith("p1", "att-df", refused));
    expect(api.simulate).toHaveBeenCalledTimes(1);
    fireEvent.click(again);
    await waitFor(() => expect(api.simulate).toHaveBeenCalledTimes(2));
  });

  it("says outside a plan that the loader's builder could not start, and what builds it", async () => {
    const outside = {
      ...finder(),
      sourceRecord: {
        status: "resolved",
        recordedAt: "2026-11-28T04:11:43+00:00",
        pickedBy: String(BOB),
        goesOn: { status: "builds-the-node", nodeId: "n1", reason: "the node's builder writes the loader" },
      },
    } as unknown as AgentAttachment;
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, outside] });
    api.claimGoesOn.mockResolvedValue({
      delegated: { status: "skipped", reason: "this node is being solved: wait for its Solve to end" },
    });
    renderAs(BOB, true);
    expect(
      await screen.findByText(/could not start: this node is being solved.*Solve this node/, {}, { timeout: 3000 }),
    ).toBeTruthy();
  });

  it("asks again after a Step that left its loader waiting, and steps on in plan order", async () => {
    // Steps go in plan order: the Step a go-on started approved an earlier
    // node, and the go-on stays until a Step acts on its loader.
    api.listAttachments.mockResolvedValue({ attachments: [BUILDER, finder("step")] });
    let asks = 0;
    api.claimGoesOn.mockImplementation(async () => (++asks <= 2 ? { delegated: goesOn("step") } : { delegated: null }));
    renderAs(BOB);
    await waitFor(() => expect(api.simulate).toHaveBeenCalledTimes(2), { timeout: 3000 });
    expect(api.simulate.mock.calls.map((call) => call[2])).toEqual(["step", "step"]);
  });

  it("waits its turn when the plan was busy, with no report and no toast", async () => {
    // Someone's run held the plan when his tab started: the start was
    // refused as busy, so the go-on is kept, and his tab asks again.
    const busy = "a simulation is already running for this attachment";
    api.simulate.mockRejectedValueOnce(
      Object.assign(new Error(busy), { status: 409, body: { error: busy, busy: true } }),
    );
    let asks = 0;
    api.claimGoesOn.mockImplementation(async () => (++asks === 1 ? { delegated: goesOn("build") } : { delegated: null }));
    renderAs(BOB, true);
    await waitFor(() => expect(api.claimGoesOn).toHaveBeenCalledTimes(2), { timeout: 3000 });
    await settle();
    expect(api.claimGoesOn.mock.calls.map((call) => call.length)).toEqual([2, 2]);
    expect(screen.queryByText(/could not go on/)).toBeNull();
  });

  it("runs nothing when the server says the plan went on without it", async () => {
    api.claimGoesOn.mockResolvedValue({ delegated: null });
    renderAs(BOB);
    await waitFor(() => expect(api.claimGoesOn).toHaveBeenCalledTimes(1));
    await settle();
    expect(api.simulate).not.toHaveBeenCalled();
    expect(api.validateNode).not.toHaveBeenCalled();
  });
});
