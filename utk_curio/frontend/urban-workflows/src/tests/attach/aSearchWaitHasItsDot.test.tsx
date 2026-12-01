/**
 * Step 5.16 of the agent chat plan, from the 11-30 dev check of #1664
 * (ci-reports/plan-rows-titles-dev-1130/SUMMARY.md, side finding 3): a node's
 * Dataset Finder that found no usable source waits for the person, who must
 * ask it for another search or add a dataset. The listing names that wait
 * (`waitsForSearch`), as it names a pick's (`waitsForYou`), but the rail and
 * the badges read the pick's alone, so no dot showed for it.
 *
 * Both waits show the waiting dot, on the agent's rail entry, on its group's
 * and on its badges, and the dot, the entry's and the badge's names and Curio's
 * tooltip say which wait it is: a pick of the node's source, or another search.
 */
import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => ({}) }));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));
const mockCtx = jest.fn();
jest.mock("../../providers/agents/AgentAttachmentsProvider", () => ({
  useAgentAttachmentsContext: () => mockCtx(),
}));

import { AgentAvatarBadge } from "../../components/agents/attach/AgentAvatarBadge";
import { NodeAgentBadges } from "../../components/agents/attach/NodeAgentBadges";
import { AgentRail } from "../../components/agents/attach/chat/AgentRail";
import type { AgentAttachment } from "../../services/agents";
import { getByTooltip } from "../_support/tooltips";

/** What an agent waits for you to do, as its dot, its names and its tooltip
 *  say it. */
const PICK = "waits for you to pick a source";
const SEARCH = "waits for you to ask for another search or add a dataset";
const capital = (words: string) => `${words.charAt(0).toUpperCase()}${words.slice(1)}`;

/** An agent on the node *targetId*, and what the listing says it waits on. */
function agent(attachmentId: string, name: string, targetId: string, waits: Partial<AgentAttachment> = {}): AgentAttachment {
  return {
    attachmentId,
    coord: name === "Dataset Finder" ? "agent.curio.dataset-finder@1" : "agent.curio.node-builder@1",
    target: { kind: "node", targetId },
    sessionId: "s1",
    revision: 1,
    name,
    category: name === "Dataset Finder" ? "data" : "node",
    hooks: ["node"],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
    ...waits,
  } as AgentAttachment;
}

const NAMES: Record<string, string> = { heat: "Load heat", load: "Load buildings", map: "Heat map" };
/** The dot each element holds, by the name it is given. */
const dots = (el: HTMLElement) => within(el).queryAllByRole("img").map((dot) => dot.getAttribute("aria-label"));

function rail(attachments: AgentAttachment[]) {
  render(
    <AgentRail
      attachments={attachments}
      selectedId=""
      onOpen={jest.fn()}
      targetNameOf={(a) => NAMES[a.target.targetId ?? ""] ?? null}
      workingOf={() => null}
    />,
  );
  return screen.getByRole("navigation", { name: "Agents on this dataflow" });
}

describe("the rail shows an agent that waits for another search with its dot, saying which wait it is", () => {
  it("an entry of each wait names it, on its dot, its name and its tooltip", () => {
    const nav = rail([
      agent("df-heat", "Dataset Finder", "heat", { waitsForSearch: ["heat"] } as Partial<AgentAttachment>),
      agent("df-load", "Dataset Finder", "load", { waitsForYou: ["load"] }),
    ]);
    const searching = within(nav).getByRole("button", { name: `Dataset Finder on Load heat, ${SEARCH}` });
    expect(dots(searching)).toEqual([capital(SEARCH)]);
    expect(searching).toHaveAttribute("data-tooltip", `Dataset Finder on Load heat, ${SEARCH}`);
    const picking = within(nav).getByRole("button", { name: `Dataset Finder on Load buildings, ${PICK}` });
    expect(dots(picking)).toEqual([capital(PICK)]);
    expect(picking).toHaveAttribute("data-tooltip", `Dataset Finder on Load buildings, ${PICK}`);
  });

  it("a group shows the dot when one of its members waits for another search, and its list says which", () => {
    const nav = rail([
      agent("nb-load", "Node Builder", "load"),
      agent("nb-heat", "Node Builder", "heat"),
      agent("nb-map", "Node Builder", "map", { waitsForSearch: ["heat"] } as Partial<AgentAttachment>),
    ]);
    const group = within(nav).getByRole("button", { name: "Node Builder on 3 nodes, one waits for you" });
    expect(dots(group)).toEqual([capital(SEARCH)]);
    fireEvent.click(group);
    const list = screen.getByRole("menu", { name: "Node Builder on" });
    const waiting = within(list).getByRole("menuitem", { name: `Heat map, ${SEARCH}` });
    expect(waiting).toHaveTextContent("Heat mapwaits for you");
    expect(waiting).toHaveAttribute("data-tooltip", `Node Builder on Heat map, ${SEARCH}`);
    expect(within(list).getByRole("menuitem", { name: "Load heat" })).not.toHaveTextContent("waits for you");
  });
});

describe("a badge shows an agent that waits for another search with its dot, saying which wait it is", () => {
  it("the badge's dot, its name and its tooltip say the wait", () => {
    render(
      <AgentAvatarBadge
        attachment={agent("df-heat", "Dataset Finder", "heat", { waitsForSearch: ["heat"] } as Partial<AgentAttachment>)}
        active={false}
        onOpen={jest.fn()}
        onDetach={jest.fn()}
      />,
    );
    expect(screen.getByRole("img", { name: capital(SEARCH) })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Open chat with Dataset Finder, ${SEARCH}` })).toBeInTheDocument();
    expect(getByTooltip(document.body, `Dataset Finder ${SEARCH}`)).toBeInTheDocument();
  });

  it("a pick's badge says its own wait", () => {
    render(
      <AgentAvatarBadge
        attachment={agent("df-load", "Dataset Finder", "load", { waitsForYou: ["load"] })}
        active={false}
        onOpen={jest.fn()}
        onDetach={jest.fn()}
      />,
    );
    expect(screen.getByRole("img", { name: capital(PICK) })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Open chat with Dataset Finder, ${PICK}` })).toBeInTheDocument();
    expect(getByTooltip(document.body, `Dataset Finder ${PICK}`)).toBeInTheDocument();
  });

  it("a node's badges count the agents that wait for another search among those that wait for you", () => {
    mockCtx.mockReturnValue({
      attachments: [
        agent("df-heat", "Dataset Finder", "heat", { waitsForSearch: ["heat"] } as Partial<AgentAttachment>),
        agent("nb-heat", "Node Builder", "heat"),
      ],
      selectedId: null,
      openChat: jest.fn(),
      closeChat: jest.fn(),
      detach: jest.fn(),
    });
    render(<NodeAgentBadges nodeId="heat" />);
    const group = screen.getByRole("group", { name: "Attached agents, one waits for you" });
    expect(dots(group)).toEqual([capital(SEARCH)]);
  });
});
