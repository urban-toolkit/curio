/**
 * The report an agent that checks ends its reply with is a card in the
 * reply, in board 6's words: the verdict; each finding, a problem or a gap,
 * with its evidence and, in the asker's chat, the picture the turn saw of
 * its node; the checks on each node, passed or failed, with the rows a
 * failed one finds, or why they are left out; and the values tried, each
 * row's checks and the agent's note, with the line that says nothing was
 * kept. A picture a finding shows takes no card of its own, and "Run the
 * checks again" under the chat's newest reply sends that message in the
 * same chat.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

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
import {
  AgentReportCard,
  checkWords,
  rowsLeftOutWords,
  RUN_THE_CHECKS_AGAIN,
  statusWords,
  triesFootnote,
  valueWords,
} from "../../components/agents/content/AgentReportCard";
import type { AgentAttachment, AgentPicturePart, AgentReportPart, AgentSessionTurn } from "../../services/agents";

const PNG = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });
const ANA = { account: "9", name: "Ana" };
const PICTURE = { pictureId: "pic-1", nodeId: "chart", title: "Building heights", width: 760, height: 520 };

/** Board 6's report: Ana's question about the Loop's tallest buildings. */
const report = (overrides: Partial<AgentReportPart> = {}): AgentReportPart => ({
  type: "report",
  verdict: "Mostly right: 2 problems, 1 gap",
  findings: [
    {
      kind: "problem",
      title: "Three buildings have a height of 0 m.",
      evidence: 'With the minimum at 0 m, the check "height_m above 0" fails for 3 of 1,284 rows.',
    },
    {
      kind: "problem",
      title: "At 500 m the chart is an empty frame that says nothing.",
      evidence: "With the minimum at 500 m, no building is left.",
      picture: PICTURE,
    },
    {
      kind: "gap",
      title: "Nothing says when the heights were measured.",
      evidence: "Loop buildings' columns: `building_id, height_m, year_built`. The chart's title could name the year.",
    },
  ],
  checks: [
    {
      nodeId: "loop",
      title: "Loop buildings",
      source: "own",
      rows: 38,
      checks: [
        { check: "building_id has no empty values", passed: true },
        { check: "building_id values are unique", passed: true },
        { check: "height_m above 0", passed: true },
        { check: "Rows between 1 and 5,000", passed: true, count: 38 },
      ],
    },
  ],
  tries: [0, 150, 500].map((value, i) => ({
    try: i + 1,
    controls: [{ nodeId: "filter", widget: "min_height", label: "Minimum height", value, now: 150, units: "m" }],
    nodes: [{ nodeId: "loop", title: "Loop buildings", status: "ran", rows: [1284, 38, 0][i], checks: 1,
              failed: i === 0 ? 1 : 0 }],
    note: ["Draw", "Draw", "Empty, no words"][i],
  })),
  notesTitle: "Chart and map",
  askedBy: ANA,
  ...overrides,
});

const realCreate = URL.createObjectURL;
const realRevoke = URL.revokeObjectURL;
beforeEach(() => {
  URL.createObjectURL = jest.fn(() => "blob:picture-1");
  URL.revokeObjectURL = jest.fn();
});
afterEach(() => {
  URL.createObjectURL = realCreate;
  URL.revokeObjectURL = realRevoke;
});

const rowTexts = (table: HTMLElement) =>
  Array.from(table.querySelectorAll("tr")).map((row) => Array.from(row.children).map((cell) => cell.textContent));

describe("the report's card", () => {
  test("the board's words", () => {
    expect(RUN_THE_CHECKS_AGAIN).toBe("Run the checks again");
    expect(triesFootnote("150 m")).toBe(
      "Tries ran on the server with the values laid over the current ones. Nothing was kept, and the control still reads 150 m.",
    );
    expect(checkWords({ check: "height_m above 0", passed: true })).toBe("Passed");
    expect(checkWords({ check: "Rows between 1 and 5,000", passed: true, count: 38 })).toBe("Passed · 38 rows");
    expect(checkWords({ check: "height_m above 0", passed: false, failing: 3 })).toBe("Failed · 3 rows");
    expect(checkWords({ check: "Rows at least 1", passed: false, count: 0 })).toBe("Failed · 0 rows");
    expect(valueWords(150, "m")).toBe("150 m");
    expect(valueWords(1284)).toBe("1,284");
    expect(valueWords(["R1", "C1"])).toBe("R1, C1");
    expect(rowsLeftOutWords("Bob")).toBe(
      "The rows are left out: they are Bob's own results, and everyone in this dataflow sees this chat.",
    );
    expect(statusWords("browser-only")).toBe("It runs only in a browser, so nothing was checked.");
  });

  test("as board 6 draws it: the verdict, the findings, the checks at the current value and the values tried", async () => {
    const readPicture = jest.fn(async () => PNG);
    const { container } = render(<AgentReportCard part={report()} viewerAccount="9" readPicture={readPicture} />);

    expect(screen.getByText("Mostly right: 2 problems, 1 gap")).toBeInTheDocument();
    expect(screen.getByText("Findings")).toBeInTheDocument();
    expect(screen.getAllByText("Problem")).toHaveLength(2);
    expect(screen.getByText("Gap")).toBeInTheDocument();
    expect(screen.getByText("Nothing says when the heights were measured.")).toBeInTheDocument();
    // A quote between backticks is set in the code font.
    expect(container.querySelector("code")?.textContent).toBe("building_id, height_m, year_built");
    // The picture the turn saw of the chart, read for Ana alone, beside its finding.
    const picture = await screen.findByRole("img", { name: "Picture of Building heights as your tab showed it" });
    expect(picture).toHaveAttribute("src", "blob:picture-1");
    expect(readPicture).toHaveBeenCalledWith("pic-1");
    expect(picture.closest("[data-curio-finding]")).toHaveTextContent("At 500 m the chart is an empty frame");

    expect(screen.getByText("Checks on Loop buildings, at the current 150 m")).toBeInTheDocument();
    const checks = container.querySelector('[data-curio-report-checks="loop"] table') as HTMLElement;
    expect(rowTexts(checks)).toEqual([
      ["building_id has no empty values", "Passed"],
      ["building_id values are unique", "Passed"],
      ["height_m above 0", "Passed"],
      ["Rows between 1 and 5,000", "Passed · 38 rows"],
    ]);

    const tried = container.querySelector("[data-curio-report-tries] table") as HTMLElement;
    expect(rowTexts(tried)).toEqual([
      ["Minimum height", "Loop buildings", "Checks", "Chart and map"],
      ["0 m", "1,284 rows", "1 failed", "Draw"],
      ["150 m, now", "38 rows", "All passed", "Draw"],
      ["500 m", "0 rows", "All passed", "Empty, no words"],
    ]);
    expect(
      screen.getByText(
        "Tries ran on the server with the values laid over the current ones. Nothing was kept, and the control still reads 150 m.",
      ),
    ).toBeInTheDocument();
  });

  test("the verdict counts the problems and gaps its findings hold, beside the model's own word", () => {
    // The Evaluator's dev check: a block counted 1 problem where it held 2.
    const miscounted = render(
      <AgentReportCard part={report({ verdict: "Mostly right: 1 problem, 1 gap" })} viewerAccount="9" />,
    );
    expect(screen.getByText("Mostly right: 2 problems, 1 gap")).toBeInTheDocument();
    miscounted.unmount();

    const [problem] = report().findings;
    const one = render(<AgentReportCard part={report({ verdict: "Not right", findings: [problem] })} viewerAccount="9" />);
    expect(screen.getByText("Not right: 1 problem")).toBeInTheDocument();
    one.unmount();

    render(<AgentReportCard part={report({ verdict: "Right", findings: [] })} viewerAccount="9" />);
    expect(screen.getByText("Right")).toBeInTheDocument();
  });

  // The verdicts the card took a count it could not strip from, or cut a word
  // of, each with the card's words: the cases the server's line for later
  // turns runs too (reports.verdict_words, test_report_verdict_cases.py).
  const VERDICTS: { name: string; verdict: string; problems: number; gaps: number; shown: string }[] = JSON.parse(
    fs.readFileSync(path.join(__dirname, "../../components/agents/content/reportVerdicts.cases.json"), "utf8"),
  ).cases;

  test.each(VERDICTS.map((one) => [one.name, one] as const))("the card's verdict: %s", (_name, one) => {
    const findings = [
      ...Array.from({ length: one.problems }, (_, i) => ({ kind: "problem" as const, title: `Problem ${i + 1}` })),
      ...Array.from({ length: one.gaps }, (_, i) => ({ kind: "gap" as const, title: `Gap ${i + 1}` })),
    ];
    const { container } = render(
      <AgentReportCard part={report({ verdict: one.verdict, findings })} viewerAccount="9" />,
    );
    expect(container.querySelector("[data-curio-report] > span")?.textContent).toBe(one.shown);
  });

  test("a failed check shows the rows it finds under it", () => {
    const failed = report({
      checks: [{
        nodeId: "loop", title: "Loop buildings", rows: 1284, checks: [{
          check: "height_m above 0", passed: false, failing: 3,
          failingRows: { columns: ["building_id", "height_m"], rows: [
            { building_id: 2231, height_m: 0 }, { building_id: 2232, height_m: 0 }, { building_id: 3107, height_m: 0 },
          ] },
        }],
      }],
    });
    const { container } = render(<AgentReportCard part={failed} viewerAccount="9" />);

    const row = container.querySelector('[data-curio-check="failed"]') as HTMLElement;
    expect(row).toHaveTextContent("height_m above 0");
    expect(within(row).getByText("Failed · 3 rows")).toBeInTheDocument();
    const rows = container.querySelector("[data-curio-failing-rows]") as HTMLElement;
    expect(rowTexts(rows)).toEqual([
      ["building_id", "height_m"],
      ["2231", "0"],
      ["2232", "0"],
      ["3107", "0"],
    ]);
  });

  test("rows not everyone may see are left out, and the card says so in their place", () => {
    const left = report({
      askedBy: { account: "4", name: "Bob" },
      checks: [{
        nodeId: "loop", title: "Loop buildings", rows: 9,
        checks: [{ check: "building_id values are unique", passed: false, failing: 2, rowsLeftOut: true }],
      }],
    });
    const { container } = render(<AgentReportCard part={left} viewerAccount="9" />);

    expect(screen.getByText("Failed · 2 rows")).toBeInTheDocument();
    expect(screen.getByText(rowsLeftOutWords("Bob"))).toBeInTheDocument();
    expect(container.querySelector("[data-curio-failing-rows]")).toBeNull();
  });

  test("in another member's chat a finding says what its picture showed, with no picture and no read", () => {
    const readPicture = jest.fn(async () => PNG);
    render(<AgentReportCard part={report()} viewerAccount="7" readPicture={readPicture} />);

    expect(
      screen.getByText("The picture showed Ana's view of their own results, so only Ana sees it."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(readPicture).not.toHaveBeenCalled();
  });

  test("a finding's picture of an image the node made reads as that picture's own card does", async () => {
    const frame = {
      pictureId: "pic-2", nodeId: "frames", tool: "node.output.picture", row: 4, at: 2.5, title: "Frames",
      width: 640, height: 360,
    };
    const findings = [{ kind: "problem" as const, title: "Row 4 counts 3 cars where its frame shows 5.", picture: frame }];
    const readPicture = jest.fn(async () => PNG);
    const asker = render(<AgentReportCard part={report({ findings })} viewerAccount="9" readPicture={readPicture} />);

    const picture = await screen.findByRole("img", { name: "Picture of Frames, row 4 at 2.5 s as the server drew it" });
    expect(picture).toHaveAttribute("src", "blob:picture-1");
    expect(readPicture).toHaveBeenCalledWith("pic-2");
    asker.unmount();

    render(<AgentReportCard part={report({ findings })} viewerAccount="7" readPicture={readPicture} />);
    expect(
      screen.getByText("The picture showed the node's output as Ana's canvas shows it, so only Ana sees it."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(readPicture).toHaveBeenCalledTimes(1);
  });

  test("a node with nothing to check says why, and a report of one control's tries names no current value for it", () => {
    const unread = report({
      checks: [{ nodeId: "parks", title: "Parks map", status: "browser-only", checks: [] }],
      tries: [],
    });
    render(<AgentReportCard part={unread} viewerAccount="9" nodeNameOf={() => null} />);

    expect(screen.getByText("Checks on Parks map")).toBeInTheDocument();
    expect(screen.getByText("It runs only in a browser, so nothing was checked.")).toBeInTheDocument();
    expect(screen.queryByText("Values tried")).toBeNull();
  });

  test("its look is board 6's, in the palette's tokens", () => {
    const css = fs.readFileSync(
      path.resolve(__dirname, "../../components/agents/content/AgentReportCard.module.css"),
      "utf8",
    );
    // Every rule whose selectors name the class, as one body.
    const rule = (name: string) =>
      Array.from(css.matchAll(/([^{}]+)\{([^}]*)\}/g))
        .filter(([, selectors]) => new RegExp(`\\.${name}(?![\\w-])`).test(selectors))
        .map(([, , body]) => body)
        .join("\n");
    expect(rule("card")).toMatch(/padding:\s*12px 16px/);
    expect(rule("card")).toMatch(/background:\s*var\(--curio-surface-muted\)/);
    expect(rule("card")).toMatch(/border-radius:\s*12px/);
    expect(rule("card")).toMatch(/gap:\s*12px/);
    expect(rule("verdict")).toMatch(/font-size:\s*13\.6px/);
    expect(rule("verdict")).toMatch(/color:\s*var\(--curio-category-agent-evaluate-on-tint\)/);
    expect(rule("dot")).toMatch(/background:\s*var\(--curio-category-agent-evaluate-fg\)/);
    expect(rule("heading")).toMatch(/text-transform:\s*uppercase/);
    expect(rule("heading")).toMatch(/letter-spacing:\s*0\.06em/);
    expect(rule("finding")).toMatch(/background:\s*var\(--curio-card-bg\)/);
    expect(rule("finding")).toMatch(/border-radius:\s*8px/);
    expect(rule("problem")).toMatch(/color:\s*var\(--curio-danger-text\)/);
    expect(rule("thumb")).toMatch(/width:\s*120px/);
    expect(rule("thumb")).toMatch(/height:\s*76px/);
    expect(rule("passed")).toMatch(/color:\s*var\(--curio-success-text\)/);
    expect(rule("failed")).toMatch(/color:\s*var\(--curio-danger-text\)/);
    expect(rule("code")).toMatch(/font-family:\s*var\(--curio-font-mono\)/);
    expect(rule("again")).toMatch(/align-self:\s*center/);
    expect(rule("again")).toMatch(/border-radius:\s*9999px/);
  });
});

describe("a reply that ends with a report", () => {
  const attachment: AgentAttachment = {
    attachmentId: "a1",
    coord: "agent.curio.generated-content-evaluator@1",
    target: { kind: "canvas" },
    sessionId: "s1",
    revision: 1,
    name: "Evaluator",
    category: "evaluate",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
  };
  const picture: AgentPicturePart = { type: "picture", ...PICTURE, askedBy: ANA };
  const other: AgentPicturePart = { ...picture, pictureId: "pic-2", nodeId: "map", title: "Loop map" };
  const turn: AgentSessionTurn = {
    role: "agent",
    text: "Mostly. This is advice: I changed nothing and kept nothing.",
    content: [picture, other, report()],
  };

  function renderTurn(newest: boolean, onSendMessage = jest.fn()) {
    const actions = { onComposePrompt: jest.fn(), beginPackageReview: jest.fn(), viewerAccount: "9", onSendMessage };
    render(
      <MemoryRouter>
        <AgentTurn turn={turn} attachment={attachment} tint="" meta={null} actions={actions} newest={newest} />
      </MemoryRouter>,
    );
    return onSendMessage;
  }

  test("a picture a finding shows takes no card of its own; any other picture keeps its card", () => {
    renderTurn(true);
    expect(screen.queryByText("Looked at Building heights")).toBeNull();
    expect(screen.getByText("Looked at Loop map")).toBeInTheDocument();
    expect(document.querySelector("[data-curio-report]")).not.toBeNull();
  });

  test("under the chat's newest reply, Run the checks again sends that message in the same chat", () => {
    const onSendMessage = renderTurn(true);
    fireEvent.click(screen.getByRole("button", { name: "Run the checks again" }));
    expect(onSendMessage).toHaveBeenCalledWith("Run the checks again");
  });

  test("an older reply offers no Run the checks again", () => {
    renderTurn(false);
    expect(screen.queryByRole("button", { name: "Run the checks again" })).toBeNull();
  });
});
