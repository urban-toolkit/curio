import React from "react";
import { act, render, screen, fireEvent, within } from "@testing-library/react";

const mockCtx = jest.fn();
jest.mock("../../providers/agents/AgentAttachmentsProvider", () => ({
  useAgentAttachmentsContext: () => mockCtx(),
}));
// The badge's Clear goes through the flow; NodeAgentBadges.test.tsx says why
// the flow is stood in for.
const mockClearAgentSelection = jest.fn();
const mockFlow: { current: Record<string, unknown> } = { current: {} };
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow.current }));
// Whether the canvas is a watcher's.
const mockWatcher = { current: false };
jest.mock("../../hook/useSharedView", () => ({ useSharedView: () => mockWatcher.current }));

import { NodeAgentBadges } from "../../components/agents/attach/NodeAgentBadges";
import {
  CLEAR_AGENT_SELECTION_HINT,
  SHOW_AGENT_SELECTION_HINT,
} from "../../components/agents/attach/AgentSelectionBadge";
import { UserContext } from "../../providers/userContext";
import {
  NODE_VIEW,
  onShowAgentSelection,
  resetAgentSelections,
  setAgentSelectionStatus,
  type AgentSelectionStatus,
} from "../../utils/references/agentSelections";

/** Ana (account 12) asked the View Analyst for the 20 tallest buildings. */
const entry = (over: Record<string, unknown> = {}) => ({
  field: "building_id",
  values: Array.from({ length: 20 }, (_, i) => 1100 + i),
  agent: "View Analyst",
  coord: "agent.curio.view-analyst@1",
  attachmentId: "att-1",
  changeId: "change-1",
  asker: { account: "12", name: "Ana" },
  at: new Date().toISOString(),
  ...over,
});

const told = (status: Partial<AgentSelectionStatus>, view = NODE_VIEW) =>
  setAgentSelectionStatus("chart", view, { changeId: "change-1", state: "shown", here: 20, kind: "chart", ...status });

/** The badges of the node `chart`, in the tab of the account *account*. */
function badges(selections: unknown, account: number | null = 12) {
  return render(
    <UserContext.Provider value={{ user: account === null ? null : { id: account } } as never}>
      <NodeAgentBadges nodeId="chart" selections={selections} />
    </UserContext.Provider>,
  );
}

const badge = () => screen.getByRole("group", { name: "Agent's selection" });

beforeEach(() => {
  jest.clearAllMocks();
  resetAgentSelections();
  mockCtx.mockReturnValue(null);
  mockFlow.current = { clearAgentSelection: mockClearAgentSelection };
  mockWatcher.current = false;
});

describe("the badge of an agent's selection, below its view", () => {
  it("every tab shows it, with no agent attached here: who made it and who asked, with Clear", () => {
    badges({ [NODE_VIEW]: entry() }, 7);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 20 buildings\s*Clear$/);
    expect(within(badge()).getByRole("button", { name: "Clear" })).toHaveAttribute(
      "data-tooltip",
      CLEAR_AGENT_SELECTION_HINT,
    );
    expect(screen.queryByRole("button", { name: "Show" })).toBeNull();
  });

  it("says how many of its values the view holds in this tab", () => {
    told({ here: 15 });
    badges({ [NODE_VIEW]: entry() }, 7);
    expect(badge()).toHaveTextContent("View Analyst, asked by Ana: 20 buildings, 15 here");
  });

  it("the asker's tab leaves the count out while the view holds them all, and says it when it does not", () => {
    told({ here: 20 });
    const { unmount } = badges({ [NODE_VIEW]: entry() }, 12);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 20 buildings\s*Clear$/);
    unmount();
    told({ here: 15 });
    badges({ [NODE_VIEW]: entry() }, 12);
    expect(badge()).toHaveTextContent("View Analyst, asked by Ana: 20 buildings, 15 here");
  });

  it("a watcher's badge has the count and no Clear", () => {
    mockWatcher.current = true;
    told({ here: 20 });
    badges({ [NODE_VIEW]: entry() }, 9);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 20 buildings, 20 here$/);
    expect(screen.queryByRole("button", { name: "Clear" })).toBeNull();
  });

  it("Show, once a person's own selection replaced it here, asks the view to show it again", () => {
    const show = jest.fn();
    onShowAgentSelection("chart", NODE_VIEW, show);
    told({ state: "dismissed", here: 15 });
    badges({ [NODE_VIEW]: entry() }, 7);
    const button = within(badge()).getByRole("button", { name: "Show" });
    expect(button).toHaveAttribute("data-tooltip", SHOW_AGENT_SELECTION_HINT);
    fireEvent.click(button);
    expect(show).toHaveBeenCalledTimes(1);
    expect(mockClearAgentSelection).not.toHaveBeenCalled();
  });

  it("Clear takes it off the view for everyone, through the flow", () => {
    badges({ [NODE_VIEW]: entry() }, 7);
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(mockClearAgentSelection).toHaveBeenCalledWith("chart", NODE_VIEW);
  });

  it("a view that no longer has the key field says so, with Clear", () => {
    told({ state: "gone", here: null });
    badges({ [NODE_VIEW]: entry() }, 7);
    expect(badge()).toHaveTextContent(/^View Analyst’s 20 buildings: this chart no longer has building_id\s*Clear$/);
    expect(screen.queryByRole("button", { name: "Show" })).toBeNull();
  });

  it("what the view said of the selection before this one is not this one's", () => {
    told({ changeId: "change-0", here: 3 });
    badges({ [NODE_VIEW]: entry() }, 7);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 20 buildings\s*Clear$/);
  });

  it("reopened days later, it says when it was asked", () => {
    const at = new Date();
    at.setDate(at.getDate() - 3);
    badges({ [NODE_VIEW]: entry({ at: at.toISOString() }) }, 12);
    const weekday = at.toLocaleDateString("en-US", { weekday: "long" });
    expect(badge()).toHaveTextContent(`View Analyst, asked by Ana on ${weekday}: 20 buildings`);
  });

  it("follows the view as it counts, shows and is replaced", () => {
    badges({ [NODE_VIEW]: entry() }, 7);
    expect(badge()).toHaveTextContent(/: 20 buildings\s*Clear$/);
    act(() => told({ here: 15 }));
    expect(badge()).toHaveTextContent(", 15 here");
    act(() => told({ state: "dismissed", here: 15 }));
    expect(screen.getByRole("button", { name: "Show" })).toBeInTheDocument();
  });

  it("an Autark node's views each have their badge, as wide as the node, and the attached agents below them", () => {
    mockCtx.mockReturnValue({
      attachments: [
        {
          attachmentId: "att-1",
          coord: "agent.curio.view-analyst@1",
          target: { kind: "node", targetId: "chart" },
          name: "View Analyst",
          category: "view",
          hooks: ["node"],
        },
      ],
      selectedId: null,
      openChat: jest.fn(),
      closeChat: jest.fn(),
      detach: jest.fn(),
    });
    const { container } = badges(
      { city: entry({ values: [1, 2, 3], layer: "buildings" }), "plot-1": entry({ changeId: "change-2" }) },
      7,
    );
    const groups = within(container).getAllByRole("group");
    expect(groups.map((group) => group.getAttribute("aria-label"))).toEqual([
      "Agent's selection in view city",
      "Agent's selection in view plot-1",
      "Attached agents",
    ]);
    expect(groups[0]).toHaveTextContent("View Analyst, asked by Ana: 3 buildings");
  });

  it("a node no agent selected in has no badge", () => {
    const { container } = badges({ [NODE_VIEW]: { field: "building_id" } }, 7);
    expect(container).toBeEmptyDOMElement();
  });
});
