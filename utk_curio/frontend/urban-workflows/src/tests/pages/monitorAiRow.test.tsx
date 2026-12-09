/**
 * The monitor's AI row (pages/monitor/AiRow.tsx), under the status row: each
 * model of this Curio's endpoint file a line of a table, in the file's order,
 * its name, Curio's default marked, the chip of its state's words, and its
 * input and output tokens, requests and failed requests over the last 7
 * days, all said by statusWords.ts, with its details in a hover card anywhere
 * on its line, as a status item's anywhere on its row. The words are asserted
 * as a person reads them.
 *
 * Every moment is made in the browser's time zone and the clock is fixed, so
 * the words read the same in any zone.
 */
import React from "react";
import "@testing-library/jest-dom";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { MonitorStatus, MonitorStatusItem, MonitorStatusModel } from "../../api/monitorApi";
import { TooltipLayer } from "../../components/tooltip/TooltipLayer";
import { resetTooltipStore, setTooltipTimings, tooltipStore } from "../../components/tooltip/tooltipStore";
import { AiRow, ModelCard } from "../../pages/monitor/AiRow";
import { StatusRow } from "../../pages/monitor/StatusRow";

/** A moment of 2026 in the browser's time zone, as the payload's ISO time. */
const at = (month: number, day: number, hours: number, minutes: number, seconds = 0) =>
  new Date(2026, month - 1, day, hours, minutes, seconds).toISOString();

const NOW = new Date(2026, 11, 4, 17, 42);
const CHECKED = at(12, 4, 17, 5);
const BEGAN = at(12, 1, 0, 5);

function model(fields: Partial<MonitorStatusModel> & Pick<MonitorStatusModel, "name">): MonitorStatusModel {
  return {
    id: `llm:${fields.name}`,
    default: false,
    state: "online",
    reason: null,
    httpStatus: null,
    lastOnline: CHECKED,
    lastChecked: CHECKED,
    since: BEGAN,
    requests: 0,
    failed: 0,
    inputTokens: 0,
    outputTokens: 0,
    ...fields,
  };
}

const DEFAULT_MODEL = model({
  name: "deepseek-chat", default: true, requests: 1204, failed: 3, inputTokens: 4912345, outputTokens: 96000,
});
const OFFLINE_MODEL = model({
  name: "qwen3-coder", state: "offline", reason: "http_status", httpStatus: 502, lastOnline: at(12, 4, 16, 5),
  requests: 310, failed: 12, inputTokens: 1234567, outputTokens: 85000,
});
const GEMMA = model({ name: "gemma-3-27b", requests: 95, inputTokens: 18200, outputTokens: 950 });
const MISTRAL = model({ name: "mistral-small" });
const UNREADABLE_MODEL = model({
  name: "gemma-3-27b", state: "query_issue", reason: "unreadable", lastOnline: at(12, 4, 9, 30),
});
const WAITING_MODEL = model({
  name: "mistral-small", state: "waiting", lastOnline: null, lastChecked: null, since: null,
});

const ITEMS: MonitorStatusItem[] = [
  { id: "llm", group: "curio", name: null, sources: [], state: "online", reason: null, httpStatus: null,
    failed: null, of: null, lastOnline: CHECKED, lastChecked: CHECKED, since: BEGAN },
  { id: "web_search", group: "curio", name: null, sources: [], state: "online", reason: null, httpStatus: null,
    failed: null, of: null, lastOnline: CHECKED, lastChecked: CHECKED, since: BEGAN },
];

/** The row of board A: three of four models online. */
const BOARD: MonitorStatus = {
  lastRound: CHECKED,
  items: ITEMS,
  models: [DEFAULT_MODEL, OFFLINE_MODEL, GEMMA, MISTRAL],
};

const USED_BY_DEFAULT = "Used for agent runs; Curio's default, the model guests and new accounts answer with";
const USED_BY_PICK = "Used for agent runs of accounts that pick it in API Settings";

/** The offline model's hover card, line by line. */
const OFFLINE_CARD = [
  "qwen3-coder",
  "Offline: HTTP 502",
  "Last online 16:05 (1 h 37 min ago)",
  "Last checked 17:05",
  USED_BY_PICK,
];

/** Each line of the table: the model's name, its mark, then its other cells' words. */
function linesOf(): string[][] {
  return screen.getAllByTestId("monitor-ai-model").map((line) => {
    const [name, ...cells] = Array.from(line.children);
    return [
      name.childNodes[0]?.textContent ?? "",
      name.querySelector("span")?.textContent ?? "",
      ...cells.map((cell) => cell.textContent ?? ""),
    ];
  });
}

/** The line of the model *id*. */
function lineOf(id: string): HTMLElement {
  const line = screen.getAllByTestId("monitor-ai-model").find((each) => each.getAttribute("data-model-id") === id);
  if (!line) throw new Error(`No line of ${id}`);
  return line;
}

/** The chip of the model *id*. */
function chipOf(id: string): HTMLElement {
  const chip = lineOf(id).querySelector<HTMLElement>(`[data-model-status="${id}"]`);
  if (!chip) throw new Error(`No chip of ${id}`);
  return chip;
}

/** Each line of a model's hover card. */
function cardLines(element: HTMLElement): string[] {
  const card = within(element).getByTestId("monitor-ai-card");
  return Array.from(card.children).map((line) => line.textContent ?? "");
}

function linesOfCard(shown: MonitorStatusModel): string[] {
  const { container } = render(<ModelCard model={shown} now={NOW} />);
  return cardLines(container);
}

/** Each item of the status row: its name and its chip's words. */
function statusRows(): string[][] {
  return screen
    .getAllByTestId("monitor-status-item")
    .map((row) => Array.from(row.children).map((part) => part.textContent ?? ""));
}

beforeEach(() => resetTooltipStore());

describe("the AI row", () => {
  test("each model of the endpoint file a line, in its order: its name, Curio's default marked, its chip and its counts", () => {
    render(<AiRow status={BOARD} now={NOW} />);
    expect(screen.getByRole("heading", { name: "AI" })).toBeInTheDocument();
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe(
      "3 of 4 online. Checked every hour; last check 17:05. Tokens, requests and failed over the last 7 days."
    );
    const table = screen.getByTestId("monitor-ai-models");
    expect(within(table).getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
      "Model", "Status", "Input tokens", "Output tokens", "Requests", "Failed",
    ]);
    expect(linesOf()).toEqual([
      ["deepseek-chat", "Curio default", "Online", "4.9M", "96K", "1.2K", "3"],
      ["qwen3-coder", "", "Offline, last online 16:05", "1.2M", "85K", "310", "12"],
      ["gemma-3-27b", "", "Online", "18.2K", "950", "95", "0"],
      ["mistral-small", "", "Online", "0", "0", "0", "0"],
    ]);
    expect(within(lineOf("llm:deepseek-chat")).getByText("Curio default")).toHaveClass("defaultMark");
  });

  test("each count is right-aligned, and nothing in a line asks for a hover of its own, nor has a title", () => {
    render(<AiRow status={BOARD} now={NOW} />);
    const lines = screen.getAllByTestId("monitor-ai-model");
    expect(lines).toHaveLength(4);
    for (const line of lines) {
      const counts = Array.from(line.children).slice(2) as HTMLElement[];
      expect(counts).toHaveLength(4);
      for (const cell of counts) expect(cell).toHaveClass("num");
      // The line's own card is its one hover.
      expect(line.querySelectorAll("[data-tooltip], [data-tooltip-content]")).toHaveLength(0);
    }
    expect(screen.getByTestId("monitor-ai").querySelector("[title]")).toBeNull();
  });

  test("a chip's colour is its state's, and its words always say the state too", () => {
    render(<AiRow status={{ lastRound: CHECKED, items: ITEMS, models: [
      DEFAULT_MODEL, OFFLINE_MODEL, UNREADABLE_MODEL, WAITING_MODEL,
    ] }} now={NOW} />);
    expect(chipOf("llm:deepseek-chat")).toHaveClass("chip", "chip_good");
    expect(chipOf("llm:deepseek-chat")).toHaveTextContent("Online");
    expect(chipOf("llm:qwen3-coder")).toHaveClass("chip", "chip_danger");
    expect(chipOf("llm:qwen3-coder")).toHaveTextContent("Offline, last online 16:05");
    expect(chipOf("llm:gemma-3-27b")).toHaveClass("chip", "chip_warn");
    expect(chipOf("llm:gemma-3-27b")).toHaveTextContent("Query issue, last worked 09:30");
    expect(chipOf("llm:mistral-small")).toHaveClass("chip", "chip_neutral");
    expect(chipOf("llm:mistral-small")).toHaveTextContent("Waiting for the first check");
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe(
      "1 of 4 online. Checked every hour; last check 17:05. Tokens, requests and failed over the last 7 days."
    );
  });

  test("two lines of one name are two models, each its own line", () => {
    render(<AiRow status={{ lastRound: CHECKED, items: ITEMS, models: [
      DEFAULT_MODEL, { ...OFFLINE_MODEL, id: "llm:deepseek-chat#2", name: "deepseek-chat" },
    ] }} now={NOW} />);
    expect(linesOf().map((line) => line.slice(0, 3))).toEqual([
      ["deepseek-chat", "Curio default", "Online"],
      ["deepseek-chat", "", "Offline, last online 16:05"],
    ]);
    expect(chipOf("llm:deepseek-chat#2")).toHaveClass("chip_danger");
  });

  test("on the page the table sits in a card, as LLM performance's By model table", () => {
    render(<AiRow status={BOARD} now={NOW} />);
    const table = screen.getByTestId("monitor-ai-models");
    expect(table).toHaveClass("table", "tokenTable");
    expect(table.parentElement).toHaveClass("tableScroll");
    expect(table.parentElement?.parentElement).toHaveClass("card");
  });

  test("in the drawer the caption is shorter and the table scrolls sideways", () => {
    render(<AiRow status={BOARD} now={NOW} compact />);
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe(
      "3 of 4 online; last check 17:05; figures over 7 days"
    );
    expect(screen.getByTestId("monitor-ai-models").parentElement).toHaveClass("tableScroll");
  });

  test("before the first check every model waits", () => {
    const first: MonitorStatus = { lastRound: null, items: [], models: [
      { ...WAITING_MODEL, id: "llm:deepseek-chat", name: "deepseek-chat", default: true }, WAITING_MODEL,
    ] };
    const page = render(<AiRow status={first} now={NOW} />);
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe(
      "First check running. Tokens, requests and failed over the last 7 days."
    );
    expect(linesOf().map((line) => line.slice(0, 3))).toEqual([
      ["deepseek-chat", "Curio default", "Waiting for the first check"],
      ["mistral-small", "", "Waiting for the first check"],
    ]);
    page.unmount();
    render(<AiRow status={first} now={NOW} compact />);
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe("First check running; figures over 7 days");
  });

  test("after a round, while every model still waits for its first check, the caption says it runs", () => {
    // Models a new endpoint file named, which no round has checked yet; the
    // status row's caption still counts its own items.
    const named: MonitorStatus = { lastRound: CHECKED, items: ITEMS, models: [
      { ...WAITING_MODEL, id: "llm:deepseek-chat", name: "deepseek-chat", default: true }, WAITING_MODEL,
    ] };
    const page = render(<AiRow status={named} now={NOW} />);
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe(
      "First check running. Tokens, requests and failed over the last 7 days."
    );
    expect(linesOf().map((line) => line.slice(0, 3))).toEqual([
      ["deepseek-chat", "Curio default", "Waiting for the first check"],
      ["mistral-small", "", "Waiting for the first check"],
    ]);
    page.unmount();
    const drawer = render(<AiRow status={named} now={NOW} compact />);
    expect(screen.getByTestId("monitor-ai-caption").textContent).toBe("First check running; figures over 7 days");
    drawer.unmount();
    render(<StatusRow status={named} now={NOW} />);
    expect(screen.getByTestId("monitor-status-caption").textContent).toBe(
      "2 of 2 online. Checked every hour; last check 17:05."
    );
  });

  test("with no model, as with no endpoint file, there is no AI row", () => {
    const absent = render(<AiRow status={{ lastRound: CHECKED, items: ITEMS }} now={NOW} />);
    expect(absent.container).toBeEmptyDOMElement();
    absent.unmount();
    const empty = render(<AiRow status={{ lastRound: CHECKED, items: ITEMS, models: [] }} now={NOW} />);
    expect(empty.container).toBeEmptyDOMElement();
  });

  test("the status row reads the same with the AI row's models as without them", () => {
    const without = render(<StatusRow status={{ lastRound: CHECKED, items: ITEMS }} now={NOW} />);
    const before = [screen.getByTestId("monitor-status-caption").textContent, statusRows()];
    expect(before).toEqual([
      "2 of 2 online. Checked every hour; last check 17:05.",
      [["Language models", "Online"], ["Web search", "Online"]],
    ]);
    without.unmount();
    render(<StatusRow status={BOARD} now={NOW} />);
    expect([screen.getByTestId("monitor-status-caption").textContent, statusRows()]).toEqual(before);
    expect(screen.queryByText("deepseek-chat")).not.toBeInTheDocument();
    expect(screen.queryByTestId("monitor-ai")).not.toBeInTheDocument();
  });
});

describe("a model's hover card", () => {
  test("Curio's default, online", () => {
    expect(linesOfCard(DEFAULT_MODEL)).toEqual([
      "deepseek-chat",
      "Online",
      "Last checked 17:05",
      USED_BY_DEFAULT,
    ]);
  });

  test("an offline model's, with the HTTP status it answered and when it was last online", () => {
    expect(linesOfCard(OFFLINE_MODEL)).toEqual(OFFLINE_CARD);
  });

  test("a query issue's says the model answers", () => {
    expect(linesOfCard(UNREADABLE_MODEL)).toEqual([
      "gemma-3-27b",
      "Query issue: the model answers, but Curio cannot read the answer",
      "Last worked 09:30 (8 h 12 min ago)",
      "Last checked 17:05",
      USED_BY_PICK,
    ]);
  });

  test("timed out, never online since checks began, and no answer", () => {
    expect(linesOfCard(model({
      name: "mistral-small", state: "offline", reason: "timed_out", lastOnline: null, since: at(12, 4, 16, 5),
    }))).toEqual([
      "mistral-small",
      "Offline: timed out",
      "Not online since checks began, 16:05",
      "Last checked 17:05",
      USED_BY_PICK,
    ]);
    expect(linesOfCard(model({ name: "mistral-small", state: "offline", reason: "no_answer" }))[1]).toBe(
      "Offline: no answer"
    );
  });

  test("before the first check", () => {
    expect(linesOfCard(WAITING_MODEL)).toEqual([
      "mistral-small",
      "Waiting for the first check",
      USED_BY_PICK,
    ]);
  });

  test("its state line has its state's colour", () => {
    const { container } = render(<ModelCard model={OFFLINE_MODEL} now={NOW} />);
    const card = within(container).getByTestId("monitor-ai-card");
    expect(card.children[1]).toHaveClass("hover_danger");
  });

  test("a line shows its card through the one Curio tooltip and takes the focus, never a title", () => {
    render(<AiRow status={BOARD} now={NOW} />);
    const line = lineOf("llm:qwen3-coder");
    expect(line).not.toHaveAttribute("title");
    expect(line).toHaveAttribute("tabindex", "0");
    // The line takes the focus, so its chip does not take it too.
    expect(chipOf("llm:qwen3-coder")).not.toHaveAttribute("tabindex");
    const id = line.getAttribute("data-tooltip-content") as string;
    expect(id).toBeTruthy();
    const { container } = render(<>{tooltipStore.registered(id)}</>);
    expect(cardLines(container)).toEqual(OFFLINE_CARD);
  });
});

/** The status row and the AI row under the one tooltip layer the app mounts,
 *  which shows what a hover finds. */
function renderWithTooltips() {
  return render(
    <>
      <TooltipLayer />
      <StatusRow status={BOARD} now={NOW} />
      <AiRow status={BOARD} now={NOW} />
    </>,
  );
}

describe("a hover anywhere on a line", () => {
  // The card shows as soon as the pointer is on the line: these tests read
  // what it says, not when.
  let restoreTimings: () => void = () => undefined;
  beforeEach(() => {
    restoreTimings = setTooltipTimings({ show: 0 });
  });
  afterEach(() => restoreTimings());

  test.each<[string, number]>([
    ["its name", 0],
    ["its chip", 1],
    ["its input tokens", 2],
    ["its output tokens", 3],
    ["its requests", 4],
    ["its failed requests", 5],
  ])("on %s shows the model's card", async (_part, cell) => {
    renderWithTooltips();
    await userEvent.hover(lineOf("llm:qwen3-coder").children[cell] as HTMLElement);
    expect(cardLines(await screen.findByRole("tooltip"))).toEqual(OFFLINE_CARD);
  });

  test.each<[string, number]>([
    ["its name", 0],
    ["its chip", 1],
  ])("as on %s of a status item's row, which shows the item's card", async (_part, part) => {
    renderWithTooltips();
    const row = screen.getAllByTestId("monitor-status-item")[0];
    await userEvent.hover(row.children[part] as HTMLElement);
    const card = within(await screen.findByRole("tooltip")).getByTestId("monitor-status-card");
    expect(card.children[0]).toHaveTextContent("Language models");
  });
});
