/**
 * A behavior registers beside its hook how its tab puts an agent's selection
 * back in a view its template declares (registry/behaviorRegistry), and the
 * badge below the view puts it back by that way: its Show
 * (components/agents/attach/AgentSelectionBadge). A package's `behaviors.js`
 * registers its way through `window.curio.registerBehavior`, as the built-in
 * behaviors do (registry/builtinBehaviors): by what its node's view hands
 * over (`window.curio.onShowAgentSelection`), or by a way of its own. A
 * behavior that registers no way puts none back, and its badge offers no
 * Show.
 *
 * The registry's side-effect imports (built-in behaviors, icons, grammar
 * adapters) are stubbed: only the `window.curio` it publishes is under test,
 * with the badge, whose attachments, flow and watcher are stood in for as in
 * agentSelectionBadge.test.tsx.
 */
jest.mock("../../registry/builtinBehaviors", () => ({}));
jest.mock("../../registry/iconRegistry", () => ({}));
jest.mock("../../adapters/vegaLiteAdapter", () => ({}));
jest.mock("../../adapters/autkGrammarAdapter", () => ({}));
jest.mock("../../providers/agents/AgentAttachmentsProvider", () => ({
  useAgentAttachmentsContext: () => null,
}));
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => ({}) }));
jest.mock("../../hook/useSharedView", () => ({ useSharedView: () => false }));

import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import "../../registry";
import { NodeAgentBadges } from "../../components/agents/attach/NodeAgentBadges";
import { UserContext } from "../../providers/userContext";
import { behaviorSelection } from "../../registry/behaviorRegistry";
import {
  AGENT_CHANGE,
  NODE_VIEW,
  agentSelectionEntries,
  onShowAgentSelection,
  resetAgentSelections,
  rowsOfAgentSelection,
  selectionInTheMountedView,
  setAgentSelectionStatus,
} from "../../utils/references/agentSelections";

/** A hook that draws nothing: these tests use a behavior's ways alone. */
const NO_HOOK = () => ({});

/** What the main bundle published for package bundles. */
function curio(): any {
  return (window as any).curio;
}

/** The View Analyst's selection of two rings, which Ana asked for. */
const ENTRY = {
  field: "ring_id",
  values: ["r1", "r2"],
  agent: "View Analyst",
  changeId: "change-1",
  asker: { account: "12", name: "Ana" },
};

/** The badges of the node *nodeId* of the behavior *behavior*, whose view
 * *view* holds the entry and says a person's own selection replaced it here. */
function dismissedBadge(nodeId: string, behavior: string, view: string = NODE_VIEW) {
  setAgentSelectionStatus(nodeId, view, { changeId: "change-1", state: "dismissed", here: 2, kind: "chart" });
  return render(
    <UserContext.Provider value={{ user: { id: 7 } } as never}>
      <NodeAgentBadges nodeId={nodeId} selections={{ [view]: ENTRY }} behavior={behavior} />
    </UserContext.Provider>,
  );
}

beforeEach(() => resetAgentSelections());

describe("a package's behavior puts an agent's selection back as the built-in ones do", () => {
  test("the main bundle hands packages the helpers the built-in behaviors put a selection back with", () => {
    expect(curio().onShowAgentSelection).toBe(onShowAgentSelection);
    expect(curio().selectionInTheMountedView).toBe(selectionInTheMountedView);
    expect(curio().agentSelectionEntries).toBe(agentSelectionEntries);
    expect(curio().rowsOfAgentSelection).toBe(rowsOfAgentSelection);
    expect(curio().setAgentSelectionStatus).toBe(setAgentSelectionStatus);
    expect(curio().AGENT_CHANGE).toBe(AGENT_CHANGE);
  });

  test("a behavior registered with the built-in way puts it back by what its node's view hands over, on Show", () => {
    curio().registerBehavior("stand-in-rings", NO_HOOK, { select: curio().selectionInTheMountedView });
    expect(behaviorSelection("stand-in-rings")).toBe(selectionInTheMountedView);
    const show = jest.fn();
    const takeBack = curio().onShowAgentSelection("rings", NODE_VIEW, show);
    try {
      dismissedBadge("rings", "stand-in-rings");
      fireEvent.click(screen.getByRole("button", { name: "Show" }));
      expect(show).toHaveBeenCalledTimes(1);
      // A tab that shows no view of the node puts nothing back.
      expect(() => selectionInTheMountedView("other-rings", NODE_VIEW)).not.toThrow();
    } finally {
      takeBack();
    }
  });

  test("a behavior registered with a way of its own puts it back by it, asked for the node and the view", () => {
    const own = jest.fn();
    curio().registerBehavior("stand-in-histograms", NO_HOOK, { select: own });
    dismissedBadge("histograms", "stand-in-histograms", "tallest");
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(own).toHaveBeenCalledWith("histograms", "tallest");
  });

  test("a behavior registered with no way puts none back, and neither does one never registered", () => {
    curio().registerBehavior("stand-in-table", NO_HOOK);
    expect(behaviorSelection("stand-in-table")).toBeNull();
    expect(behaviorSelection("never-registered")).toBeNull();
    dismissedBadge("table", "stand-in-table");
    expect(screen.queryByRole("button", { name: "Show" })).toBeNull();
    expect(screen.getByRole("group", { name: "Agent's selection" })).toHaveTextContent(
      "View Analyst, asked by Ana: 2 rings, 2 here",
    );
  });
});
