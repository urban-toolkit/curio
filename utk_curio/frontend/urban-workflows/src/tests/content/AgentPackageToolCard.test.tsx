/**
 * What a call of a tool a node package defines found shows on a card in the
 * reply, in board 4's look: the title and the rows the tool gave, as it wrote
 * them, and the name of its package under the title. The title and the values
 * take the colors of the agent's category. A call that left no card draws
 * nothing: its part holds the line the turns after it read.
 *
 * A change such a tool made is drawn as a change of its kind is, its rows and
 * their Undos among it, under the title the tool gives, with the name of its
 * package under that. The changes here are as the server sends them
 * (`test_package_tool_changes.py`).
 */
import fs from "fs";
import path from "path";
import React from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";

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
import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import { AgentPackageToolCard } from "../../components/agents/content/AgentPackageToolCard";
import type { AgentAttachment, AgentChangePart, AgentPackageToolPart, AgentSessionTurn } from "../../services/agents";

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

    expect(container.querySelector(".header")).toHaveClass("header tint_of_it", { exact: true });
    const values = Array.from(container.querySelectorAll(".value"));
    expect(values).toHaveLength(3);
    values.forEach((value) => expect(value).toHaveClass(`value ${chip}`, { exact: true }));
  });

  test("its look is board 4's, in the palette's tokens", () => {
    const css = ["AgentPackageToolCard", "TitleFrom"]
      .map((sheet) => fs.readFileSync(path.resolve(__dirname, `../../components/agents/content/${sheet}.module.css`), "utf8"))
      .join("\n");
    const rule = (name: string) => new RegExp(`(?:^|\\n)\\.${name}\\s*{([^}]*)}`).exec(css)?.[1] ?? "";
    expect(rule("card")).toMatch(/padding:\s*12px 16px/);
    expect(rule("card")).toMatch(/background:\s*var\(--curio-surface-muted\)/);
    expect(rule("card")).toMatch(/border:\s*1px solid var\(--curio-border\)/);
    expect(rule("card")).toMatch(/border-radius:\s*12px/);
    expect(rule("dot")).toMatch(/background:\s*currentColor/);
    expect(rule("title")).toMatch(/font-size:\s*13\.6px/);
    expect(rule("title")).not.toMatch(/color:/);
    expect(rule("from")).toMatch(/font-size:\s*var\(--curio-font-size-sm\)/);
    expect(rule("from")).toMatch(/font-weight:\s*400/);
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

/** What a tool of Line Tools took out of the list of a Map Editor. */
const TAKEN = {
  type: "change",
  changeId: "change-1",
  kind: "network",
  tool: "test.line-tools/drop-short",
  package: "Line Tools",
  title: "2 short lines taken out of {node}",
  summary: "2 short lines taken out of Mend the walks",
  status: "applied",
  nodeId: "edits",
  lines: ["Took out s5", "Took out s6", "left as they are: s4 kept, as asked"],
  network: {
    by: "Network Fixer",
    edits: 2,
    left: [{ lines: ["s4"], why: "kept, as asked" }],
    fixes: [
      { n: 1, title: "Took out s5", status: "applied" },
      { n: 2, title: "Took out s6", status: "applied" },
    ],
  },
} as unknown as AgentChangePart;

/** Changes of the other kinds such a tool makes, which give no title. */
const SET = {
  type: "change",
  changeId: "change-2",
  kind: "settings",
  tool: "test.line-tools/set-to-count",
  package: "Line Tools",
  summary: "Changed the settings of the Python Computation node · Sum",
  status: "applied",
  nodeId: "sum",
  settingLines: ["Most: 7"],
  lines: ["Python Computation node · Sum", "Most: 7"],
} as unknown as AgentChangePart;
const PICKED = {
  type: "change",
  changeId: "change-3",
  kind: "selection",
  tool: "test.line-tools/pick-short",
  package: "Line Tools",
  summary: "Selected 3 in Walks map",
  status: "applied",
  nodeId: "map",
  view: "*",
  field: "segment_id",
  count: 3,
  source: "last",
  lines: ["Rows picked: 3, in the dataflow's last results, by segment_id: s4, s5, s6."],
} as unknown as AgentChangePart;

describe("the card of a change a package's tool made", () => {
  type Props = Partial<React.ComponentProps<typeof AgentChangeCard>>;
  const card = (part: AgentChangePart, props: Props = {}) => (
    <AgentChangeCard part={part} nodeName="Mend the walks" onUndo={jest.fn()} {...props} />
  );
  const header = () => screen.getByRole("group", { name: /^Change: / }).querySelector(".header")!;
  const textIn = (part: ".title" | ".from") => header().querySelector(part)?.textContent;

  test("the tool's title with the node's name as its header shows it, and the package's name under it", () => {
    const { rerender } = render(card(TAKEN, { nodeName: "West walks", tintClassName: "tint_node" }));

    expect(screen.getByRole("group", { name: "Change: 2 short lines taken out of Mend the walks" })).toBeInTheDocument();
    expect([textIn(".title"), textIn(".from")]).toEqual(["2 short lines taken out of West walks", "from Line Tools"]);
    expect(header()).toHaveClass("tint_node");

    // Once the node is off the canvas, the name it had.
    rerender(card(TAKEN, { nodeName: null }));
    expect(textIn(".title")).toBe("2 short lines taken out of Mend the walks");
  });

  test("a row for each thing it did, with its own Undo, what it left, and the Undo of all", async () => {
    const onUndo = jest.fn().mockResolvedValue({});
    render(card(TAKEN, { onUndo }));

    const rows = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual(["Took out s5Undo", "Took out s6Undo"]);
    expect(screen.getByText("Left as they are: s4 kept, as asked.")).toBeInTheDocument();
    for (const button of ["Undo: Took out s6", "Undo all 2"]) {
      await act(async () => {
        fireEvent.click(screen.getByRole("button", { name: button }));
      });
    }
    expect(onUndo.mock.calls).toEqual([["change-1", false, 2], ["change-1"]]);
  });

  test.each<[AgentChangePart, string, string, string]>([
    [SET, "Sum", "Changed the settings of Sum", "Most: 7"],
    [PICKED, "Walks map", "Selected 3 segments in Walks map", PICKED.lines![0]],
  ])("with no title of the tool's it has that of its kind, and its one Undo", async (part, nodeName, title, line) => {
    const onUndo = jest.fn().mockResolvedValue({});
    render(card(part, { nodeName, onUndo }));

    expect([textIn(".title"), textIn(".from")]).toEqual([title, "from Line Tools"]);
    expect(screen.getByText(line)).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    });
    expect(onUndo.mock.calls).toEqual([[part.changeId]]);
  });

  test("a change a tool of Curio's made names no package", () => {
    render(card({ ...SET, tool: "node.settings.write", package: undefined }, { nodeName: "Sum" }));

    expect(header().textContent).toBe("Changed the settings of Sum");
    expect(header().querySelector(".from")).toBeNull();
  });

  test("the dot stays beside the first line of a title that has the package's name under it", () => {
    const css = fs.readFileSync(path.resolve(__dirname, "../../components/agents/content/AgentReviewCard.module.css"), "utf8");
    expect(css).toMatch(/\.headerFrom\s*{\s*align-items:\s*flex-start;\s*}/);
    expect(css).toMatch(/\.headerFrom \.accentDot\s*{\s*margin-top:\s*6px;\s*}/);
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
