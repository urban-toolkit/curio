/**
 * What a call of a tool a node package defines found shows on a card in the
 * reply, in board 4's look: the title and the rows the tool gave, as it wrote
 * them, and the name of its package under the title. The title and the values
 * take the colors of the agent's category. A call that left no card draws
 * nothing: its part holds the line the turns after it read.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { render, screen, within } from "@testing-library/react";

jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: { runAttachmentStream: jest.fn(), getSession: jest.fn() },
}));
// The turn's cards reach the flow provider's module graph (vega and the
// rest); the chat panel's own suite keeps it out the same way.
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ runAllNodes: jest.fn(), projectDirty: false }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));

import { MemoryRouter } from "react-router-dom";

import { AgentTurn } from "../../components/agents/attach/chat/AgentTurn";
import { drawsNothing } from "../../components/agents/attach/chat/chatPanelDerived";
import { AgentPackageToolCard } from "../../components/agents/content/AgentPackageToolCard";
import type { AgentAttachment, AgentPackageToolPart, AgentSessionTurn } from "../../services/agents";

/** What a tool that reads the shade of a place found. */
const shade = (overrides: Partial<AgentPackageToolPart> = {}): AgentPackageToolPart => ({
  type: "packageTool",
  tool: "test.shade/hours",
  package: "Shade",
  nodeId: "shade-1",
  title: "Shade at the garden's gate, 21 June: 4 h 20 min",
  rows: [
    { name: "Longest without sun", text: "From 8:10 to 10:40.", value: "2 h 30 min" },
    { name: "Buildings that shade it", text: "Within 200 m.", value: 1896 },
    { name: "Share of the day", value: 28.875 },
  ],
  said: "[This turn called test.shade/hours.]",
  ...overrides,
});

const textsOf = (row: HTMLElement) => Array.from(row.querySelectorAll(".name, .text, .value"), (one) => one.textContent);

describe("the card of a call of a package's tool", () => {
  test("the title, the package's name under it, and the rows the tool gave", () => {
    const { container } = render(<AgentPackageToolCard part={shade()} category="node" />);

    expect(container.querySelector(".title")).toHaveTextContent("Shade at the garden's gate, 21 June: 4 h 20 min");
    expect(container.querySelector(".from")).toHaveTextContent("from Shade");
    expect(within(screen.getByRole("list")).getAllByRole("listitem").map(textsOf)).toEqual([
      ["Longest without sun", "From 8:10 to 10:40.", "2 h 30 min"],
      ["Buildings that shade it", "Within 200 m.", "1,896"],
      ["Share of the day", "28.88"],
    ]);
    expect(container.textContent).not.toMatch(/shade-1|test\.shade|This turn called/);
  });

  test("its texts read as the tool wrote them", () => {
    const row = { name: "_One_", text: "[a link](https://example.org)", value: "`2`" };
    const { container } = render(<AgentPackageToolCard part={shade({ title: "**Shade** <b>now</b>", rows: [row] })} category="node" />);

    expect(container.querySelector(".title")?.textContent).toBe("**Shade** <b>now</b>");
    expect(textsOf(screen.getByRole("listitem"))).toEqual([row.name, row.text, row.value]);
    expect(container.querySelector("a, b, code")).toBeNull();
  });

  test("a card with a title alone has no list", () => {
    render(<AgentPackageToolCard part={shade({ title: "No shade all day", rows: [] })} category="node" />);

    expect(screen.getByText("No shade all day")).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
  });

  test.each<[string | null, string]>([
    ["node", "chip_node"],
    ["view", "chip_view"],
    ["a category of tomorrow", "chip_package"],
    [null, "chip_package"],
  ])("for an agent of the category %s the values take %s", (category, chip) => {
    const { container } = render(<AgentPackageToolCard part={shade()} category={category} tintClassName="tint_of_it" />);

    expect(container.querySelector(".header")).toHaveClass("header", "tint_of_it", { exact: true });
    const values = Array.from(container.querySelectorAll(".value"));
    expect(values).toHaveLength(3);
    values.forEach((value) => expect(value).toHaveClass("value", chip, { exact: true }));
  });

  test("its look is board 4's, in the palette's tokens", () => {
    const css = fs.readFileSync(
      path.resolve(__dirname, "../../components/agents/content/AgentPackageToolCard.module.css"),
      "utf8",
    );
    const rule = (name: string) => new RegExp(`(?:^|\\n)\\.${name}\\s*{([^}]*)}`).exec(css)?.[1] ?? "";
    expect(rule("card")).toMatch(/padding:\s*12px 16px/);
    expect(rule("card")).toMatch(/background:\s*var\(--curio-surface-muted\)/);
    expect(rule("card")).toMatch(/border:\s*1px solid var\(--curio-border\)/);
    expect(rule("card")).toMatch(/border-radius:\s*12px/);
    expect(rule("dot")).toMatch(/background:\s*currentColor/);
    expect(rule("title")).toMatch(/font-size:\s*13\.6px/);
    expect(rule("title")).not.toMatch(/color:/);
    expect(rule("from")).toMatch(/font-size:\s*var\(--curio-font-size-sm\)/);
    expect(rule("from")).toMatch(/color:\s*var\(--curio-text-secondary\)/);
    expect(rule("rows")).toMatch(/background:\s*var\(--curio-card-bg\)/);
    expect(rule("rows")).toMatch(/border-radius:\s*var\(--curio-radius-lg\)/);
    expect(rule("name")).toMatch(/font-weight:\s*600/);
    expect(rule("text")).toMatch(/color:\s*var\(--curio-text-body\)/);
    expect(rule("value")).toMatch(/border-radius:\s*var\(--curio-radius-pill\)/);
    expect(rule("chip_view")).toMatch(/background:\s*var\(--curio-category-agent-view-bg\)/);
    expect(rule("chip_view")).toMatch(/color:\s*var\(--curio-category-agent-view-on-tint\)/);
  });
});

describe("a reply whose turn called a package's tool", () => {
  const attachment: AgentAttachment = {
    attachmentId: "a1",
    coord: "agent.curio.node-builder@1",
    target: { kind: "node", targetId: "shade-1" },
    sessionId: "s1",
    revision: 1,
    name: "Node Builder",
    category: "node",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
  };
  /** The part of a call that left no card. */
  const noCard = shade({ title: undefined, rows: undefined });

  function renderTurn(turn: AgentSessionTurn) {
    const actions = { onComposePrompt: jest.fn(), beginPackageReview: jest.fn(), viewerAccount: "9" };
    return render(
      <MemoryRouter>
        <AgentTurn turn={turn} attachment={attachment} tint="tint_node" meta={null} actions={actions} />
      </MemoryRouter>,
    );
  }

  test("holds a card for each call that left one, under its words, in the agent's colors", () => {
    const { container } = renderTurn({
      role: "agent",
      text: "The gate is in shade for 4 h 20 min that day.",
      content: [shade(), noCard, shade({ title: "Shade at the bench: 2 h", tool: "test.shade/bench" })],
    });

    const cards = Array.from(container.querySelectorAll("[data-curio-package-tool]"));
    expect(cards.map((card) => card.querySelector(".title")?.textContent)).toEqual([
      "Shade at the garden's gate, 21 June: 4 h 20 min",
      "Shade at the bench: 2 h",
    ]);
    expect(cards.map((card) => card.getAttribute("data-curio-package-tool"))).toEqual(["test.shade/hours", "test.shade/bench"]);
    cards.forEach((card) => expect(card.querySelector(".header")).toHaveClass("tint_node"));
    expect(cards[0].querySelector(".value")).toHaveClass("chip_node");
    const words = screen.getByText("The gate is in shade for 4 h 20 min that day.");
    expect(words.compareDocumentPosition(cards[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.textContent).not.toContain("This turn called");
  });

  test("a turn takes a place in the chat for such a card, and none for the part of a call that left none", () => {
    const under = { failedCalls: 0, meta: false, canvasUnchanged: false };
    const turn = (content: AgentSessionTurn["content"]): AgentSessionTurn => ({ role: "agent", text: "{}", content });

    expect(drawsNothing(turn([noCard]), "", false, under)).toBe(true);
    expect(drawsNothing(turn([noCard, shade()]), "", false, under)).toBe(false);
  });
});
