/**
 * A check of a network of lines (network.check) shows on a card in the reply,
 * in board 2's look: how many problems in how many lines, and a row for each
 * of the five kinds, by the names the network-fixes skill gives them, with its
 * count. It names no line, since everyone in the dataflow reads the chat. The
 * distances its rows say are the check's own. A check that failed has no card,
 * and the line under the reply says why.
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
  useFlowContext: () => ({ playAllNodes: jest.fn(), projectDirty: false }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));

import { MemoryRouter } from "react-router-dom";

import { AgentTurn } from "../../components/agents/attach/chat/AgentTurn";
import { AgentNetworkCheckCard, checkRows, checkTitle } from "../../components/agents/content/AgentNetworkCheckCard";
import type { AgentAttachment, AgentNetworkCheckPart, AgentSessionTurn } from "../../services/agents";

/** A check that found problems of every kind. */
const check = (overrides: Partial<AgentNetworkCheckPart> = {}): AgentNetworkCheckPart => ({
  type: "networkCheck",
  tool: "network.check",
  nodeId: "map-1",
  layer: "input_0",
  key: "segment_id",
  tolerance: 3,
  lines: 412,
  linesInProblems: 39,
  counts: { end: 9, crossing: 1, touch: 4, duplicate: 3, part: 2 },
  openEnds: 31,
  beside: 1.5,
  parts: [3, 2],
  ...overrides,
});
const none = { end: 0, crossing: 0, touch: 0, duplicate: 0, part: 0 };

describe("the card of a network's check", () => {
  test("the problems and the lines they are in, and a row for each of the five kinds with its count", () => {
    const { container } = render(<AgentNetworkCheckCard part={check()} />);

    expect(screen.getByText("Network check: 19 problems in 39 lines")).toBeInTheDocument();
    const rows = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(rows.map((row) => Array.from(row.querySelectorAll(".name, .text, .count"), (one) => one.textContent))).toEqual([
      ["Ends that stop short", "An end within 3 m of a line, not on it.", "9"],
      ["Crossings with no shared corner", "Two lines cross and share no corner there.", "1"],
      ["Ends on a line with no corner there", "They look joined, and no route passes.", "4"],
      ["Lines drawn twice", "Two lines within 1.5 m, side by side.", "3"],
      ["Parts cut off from the rest", "Joined to nothing else: 3 lines, 2 lines.", "2"],
    ]);
    expect(container.textContent).not.toMatch(/segment_id|input_0|map-1/);
  });

  test("one problem, a large network, and none", () => {
    const one = check({ counts: { ...none, part: 1 }, linesInProblems: 1, parts: [1] });
    expect(checkTitle(one)).toBe("Network check: 1 problem in 1 line");
    expect(checkRows(one)[4].text).toBe("Joined to nothing else: 1 line.");

    const large = check({ counts: { ...none, touch: 1204 }, linesInProblems: 2310 });
    expect(checkTitle(large)).toBe("Network check: 1,204 problems in 2,310 lines");

    const sound = check({ counts: none, linesInProblems: 0, parts: [] });
    expect(checkTitle(sound)).toBe("Network check: no problems in 412 lines");
    expect(checkRows(sound).map((row) => row.count)).toEqual([0, 0, 0, 0, 0]);
    expect(checkRows(sound)[4].text).toBe("Lines joined to nothing else.");
  });

  test("the distances are the check's own", () => {
    const rows = checkRows(check({ tolerance: 0.5, beside: 0.25 }));
    expect(rows[0].text).toBe("An end within 0.5 m of a line, not on it.");
    expect(rows[3].text).toBe("Two lines within 0.25 m, side by side.");
  });

  test("of many parts cut off from the rest, the lines of the first few and how many more there are", () => {
    const part = check({ counts: { ...none, part: 20 }, parts: [14, 9, 9, 3, 2, 1, 1, 1] });
    expect(checkRows(part)[4].text).toBe(
      "Joined to nothing else: 14 lines, 9 lines, 9 lines, 3 lines, 2 lines, 1 line, 1 line, 1 line and 12 more.",
    );
  });

  test("its look is board 2's, in the palette's tokens", () => {
    const css = fs.readFileSync(
      path.resolve(__dirname, "../../components/agents/content/AgentNetworkCheckCard.module.css"),
      "utf8",
    );
    const rule = (name: string) => new RegExp(`(?:^|\\n)\\.${name}\\s*{([^}]*)}`).exec(css)?.[1] ?? "";
    expect(rule("card")).toMatch(/padding:\s*12px 16px/);
    expect(rule("card")).toMatch(/background:\s*var\(--curio-surface-muted\)/);
    expect(rule("card")).toMatch(/border:\s*1px solid var\(--curio-border\)/);
    expect(rule("card")).toMatch(/border-radius:\s*12px/);
    expect(rule("title")).toMatch(/font-size:\s*13\.6px/);
    expect(rule("title")).toMatch(/color:\s*var\(--curio-category-agent-view-fg\)/);
    expect(rule("rows")).toMatch(/background:\s*var\(--curio-card-bg\)/);
    expect(rule("rows")).toMatch(/border-radius:\s*8px/);
    expect(rule("name")).toMatch(/font-weight:\s*600/);
    expect(rule("text")).toMatch(/color:\s*var\(--curio-text-body\)/);
    expect(rule("count")).toMatch(/background:\s*var\(--curio-category-agent-view-bg\)/);
    expect(rule("count")).toMatch(/color:\s*var\(--curio-category-agent-view-on-tint\)/);
    expect(rule("count")).toMatch(/border-radius:\s*9999px/);
  });
});

describe("a reply whose turn checked a network", () => {
  const attachment: AgentAttachment = {
    attachmentId: "a1",
    coord: "agent.curio.network-fixer@1",
    target: { kind: "node", targetId: "map-1" },
    sessionId: "s1",
    revision: 1,
    name: "Network Fixer",
    category: "view",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
  };

  function renderTurn(turn: AgentSessionTurn) {
    const actions = { onComposePrompt: jest.fn(), beginPackageReview: jest.fn(), viewerAccount: "9" };
    return render(
      <MemoryRouter>
        <AgentTurn turn={turn} attachment={attachment} tint="" meta={null} actions={actions} />
      </MemoryRouter>,
    );
  }

  test("holds a card for each check, under its words", () => {
    const again = check({ counts: none, linesInProblems: 0, parts: [] });
    const { container } = renderTurn({ role: "agent", text: "19 places would break a route.", content: [check(), again] });

    const cards = Array.from(container.querySelectorAll("[data-curio-network-check]"));
    expect(cards.map((card) => card.querySelector(".title")?.textContent)).toEqual([
      "Network check: 19 problems in 39 lines",
      "Network check: no problems in 412 lines",
    ]);
    const words = screen.getByText("19 places would break a route.");
    expect(words.compareDocumentPosition(cards[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  test("a check that failed has no card, and the line under the reply says why in plain words", () => {
    const { container } = renderTurn({
      role: "agent",
      text: "Run Sidewalks first.",
      execution: {
        toolCalls: [{ tool: "network.check", status: "error", reason: "the server holds no output of what feeds West Loop map" }],
      } as AgentSessionTurn["execution"],
    });

    expect(container.querySelector("[data-curio-network-check]")).toBeNull();
    expect(
      screen.getByText("Checking a network of lines failed: the server holds no output of what feeds West Loop map"),
    ).toBeInTheDocument();
  });
});
