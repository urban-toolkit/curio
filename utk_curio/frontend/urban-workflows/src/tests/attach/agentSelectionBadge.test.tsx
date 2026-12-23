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
import { registerBehavior } from "../../registry/behaviorRegistry";
import {
  NODE_VIEW,
  onShowAgentSelection,
  resetAgentSelections,
  selectionInTheMountedView,
  setAgentSelectionStatus,
  type AgentSelectionStatus,
} from "../../utils/references/agentSelections";

// The chart's behavior puts an agent's selection back as the built-in ones
// do, by what its mounted view hands over; the plain one registers no way.
const CHART_BEHAVIOR = "test-chart";
const PLAIN_BEHAVIOR = "test-plain-chart";
registerBehavior(CHART_BEHAVIOR, (() => ({})) as never, { select: selectionInTheMountedView });
registerBehavior(PLAIN_BEHAVIOR, (() => ({})) as never);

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

/** The badges of the node `chart`, of the behavior *behavior*, in the tab of the account *account*. */
function badges(selections: unknown, account: number | null = 12, behavior: string = CHART_BEHAVIOR) {
  return render(
    <UserContext.Provider value={{ user: account === null ? null : { id: account } } as never}>
      <NodeAgentBadges nodeId="chart" selections={selections} behavior={behavior} />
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

  it("on a map's tiles, counts those of the map's own zoom that its ids stand for, and those the map lights", () => {
    // An id of zoom 17 is sixteen tiles of zoom 19.
    const coarser = { [NODE_VIEW]: entry({ field: "tile_id", values: ["17/33632/48716"] }) };
    told({ here: 16, count: 16, kind: "map" });
    const others = badges(coarser, 7);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 16 tiles, 16 here\s*Clear$/);
    others.unmount();
    const askers = badges(coarser, 12);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 16 tiles\s*Clear$/);
    askers.unmount();
    // Two ids of zoom 20 are in one tile of zoom 19.
    told({ here: 1, count: 1, kind: "map" });
    badges({ [NODE_VIEW]: entry({ field: "tile_id", values: ["20/269056/389728", "20/269057/389728"] }) }, 7);
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 1 tile, 1 here\s*Clear$/);
  });

  it("follows a map that counts more tiles than it lights, in the asker's tab too", () => {
    badges({ [NODE_VIEW]: entry({ field: "tile_id", values: ["8/65/95"] }) }, 12);
    act(() => told({ here: 0, count: 4_194_304, kind: "map" }));
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 4194304 tiles, 0 here\s*Clear$/);
    // Drawn again with tiles of a finer zoom, it lights none of them either.
    act(() => told({ here: 0, count: 16_777_216, kind: "map" }));
    expect(badge()).toHaveTextContent(/^View Analyst, asked by Ana: 16777216 tiles, 0 here\s*Clear$/);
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

  it("a view whose behavior registers no way to put a selection back offers no Show, and keeps Clear", () => {
    const show = jest.fn();
    onShowAgentSelection("chart", NODE_VIEW, show);
    told({ state: "dismissed", here: 15 });
    badges({ [NODE_VIEW]: entry() }, 7, PLAIN_BEHAVIOR);
    expect(screen.queryByRole("button", { name: "Show" })).toBeNull();
    expect(within(badge()).getByRole("button", { name: "Clear" })).toBeInTheDocument();
    expect(show).not.toHaveBeenCalled();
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
