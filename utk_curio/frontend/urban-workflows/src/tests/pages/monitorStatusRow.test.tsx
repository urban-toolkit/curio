/**
 * The monitor's status row (pages/monitor/StatusRow.tsx): Curio's own
 * services and the Discovery sources, each a name and a chip of its state's
 * words, its details in a hover card, all said by statusWords.ts. The words
 * are asserted as a person reads them.
 *
 * Every moment is made in the browser's time zone and the clock is fixed, so
 * the words read the same in any zone.
 */
import fs from "fs";
import path from "path";
import React from "react";
import "@testing-library/jest-dom";
import { render, screen, within } from "@testing-library/react";

import type { MonitorStatus, MonitorStatusItem } from "../../api/monitorApi";
import { resetTooltipStore, tooltipStore } from "../../components/tooltip/tooltipStore";
import { StatusCard, StatusRow } from "../../pages/monitor/StatusRow";
import { formatAgo, formatWhen } from "../../pages/monitor/statusWords";

/** A moment of 2026 in the browser's time zone, as the payload's ISO time. */
const at = (month: number, day: number, hours: number, minutes: number, seconds = 0) =>
  new Date(2026, month - 1, day, hours, minutes, seconds).toISOString();

const NOW = new Date(2026, 11, 4, 17, 42);
const CHECKED = at(12, 4, 17, 5);
const BEGAN = at(12, 1, 0, 5);

function item(fields: Partial<MonitorStatusItem> & Pick<MonitorStatusItem, "id">): MonitorStatusItem {
  return {
    group: "curio",
    name: null,
    sources: [],
    state: "online",
    reason: null,
    httpStatus: null,
    failed: null,
    of: null,
    lastOnline: CHECKED,
    lastChecked: CHECKED,
    since: BEGAN,
    ...fields,
  };
}

function source(id: string, name: string, fields: Partial<MonitorStatusItem> = {}): MonitorStatusItem {
  return item({ id, group: "discovery", name, sources: [name], ...fields });
}

const OVERPASS = item({
  id: "overpass", sources: ["OpenStreetMap"], state: "offline", reason: "no_answer", lastOnline: at(12, 4, 14, 5),
});
const DATA_GOV_UK = source("ckan.publishing.service.gov.uk", "data.gov.uk", {
  state: "query_issue", reason: "unreadable", lastOnline: at(12, 3, 9, 12),
});
const GEOSAMPA = source("wms.geosampa.prefeitura.sp.gov.br", "GeoSampa", {
  state: "offline", reason: "timed_out", lastOnline: null, since: at(12, 4, 16, 5),
});
const URBANTK = item({
  id: "data.urbantk.org", group: "discovery", name: "data.urbantk.org",
  sources: ["SAGE-IDOT rail crossings", "SideSeeing street captures"],
});

/** The row of the boards: nine of twelve online. */
const BOARD: MonitorStatus = {
  lastRound: CHECKED,
  items: [
    item({ id: "llm" }),
    item({ id: "web_search" }),
    OVERPASS,
    item({ id: "nominatim" }),
    item({ id: "hugging_face", sources: ["Hugging Face documentation images", "Hugging Face models"] }),
    source("data.cityofchicago.org", "City of Chicago Data Portal"),
    DATA_GOV_UK,
    source("hub.arcgis.com", "ArcGIS Hub Open Data"),
    GEOSAMPA,
    source("sentinel-cogs.s3.us-west-2.amazonaws.com", "Sentinel-2 over Chicago"),
    URBANTK,
    source("stac.overturemaps.org", "Overture Maps"),
  ],
};

const waiting = (fields: Partial<MonitorStatusItem> & Pick<MonitorStatusItem, "id">) =>
  item({ state: "waiting", lastOnline: null, lastChecked: null, since: null, ...fields });

/** A local start before its first check: nothing checked, no endpoint file. */
const FIRST_CHECK: MonitorStatus = {
  lastRound: null,
  items: [
    item({ id: "llm", state: "not_set_up", lastOnline: null, lastChecked: null, since: null }),
    waiting({ id: "web_search" }),
    waiting({ id: "overpass", sources: ["OpenStreetMap"] }),
    waiting({ id: "data.cityofchicago.org", group: "discovery", name: "City of Chicago Data Portal",
              sources: ["City of Chicago Data Portal"] }),
  ],
};

/** Each row of a card: its name and its chip's words. */
function rowsOf(card: HTMLElement): string[][] {
  return within(card)
    .getAllByTestId("monitor-status-item")
    .map((row) => Array.from(row.children).map((part) => part.textContent ?? ""));
}

/** The chip of the row named *name*. */
function chipOf(name: string): HTMLElement {
  const row = screen.getByText(name).closest('[data-testid="monitor-status-item"]') as HTMLElement;
  return row.children[1] as HTMLElement;
}

/** Each line of a hover card. */
function cardLines(element: HTMLElement): string[] {
  const card = within(element).getByTestId("monitor-status-card");
  return Array.from(card.children).map((line) => line.textContent ?? "");
}

function linesOfCard(statusItem: MonitorStatusItem): string[] {
  const { container } = render(<StatusCard item={statusItem} now={NOW} />);
  return cardLines(container);
}

beforeEach(() => resetTooltipStore());

describe("the status row", () => {
  test("Curio's services and the Discovery sources, each item its name and its state's words", () => {
    render(<StatusRow status={BOARD} now={NOW} />);
    expect(screen.getByRole("heading", { name: "Status" })).toBeInTheDocument();
    expect(screen.getByTestId("monitor-status-caption")).toHaveTextContent(
      "9 of 12 online. Checked every hour; last check 17:05."
    );
    const curio = screen.getByTestId("monitor-status-curio");
    expect(within(curio).getByRole("heading", { name: "Curio's services" })).toBeInTheDocument();
    expect(rowsOf(curio)).toEqual([
      ["Language models", "Online"],
      ["Web search", "Online"],
      ["OpenStreetMap Overpass", "Offline, last online 14:05"],
      ["OpenStreetMap Nominatim", "Online"],
      ["Hugging Face", "Online"],
    ]);
    const discovery = screen.getByTestId("monitor-status-discovery");
    expect(within(discovery).getByRole("heading", { name: "Discovery sources" })).toBeInTheDocument();
    expect(rowsOf(discovery)).toEqual([
      ["City of Chicago Data Portal", "Online"],
      ["data.gov.uk", "Query issue, last worked Dec 3, 09:12"],
      ["ArcGIS Hub Open Data", "Online"],
      ["GeoSampa", "Offline, not online since checks began"],
      ["Sentinel-2 over Chicago", "Online"],
      ["data.urbantk.org", "Online"],
      ["Overture Maps", "Online"],
    ]);
  });

  test("a chip's colour is its state's, and its words always say the state too", () => {
    render(<StatusRow status={{ ...BOARD, items: [...BOARD.items, waiting({ id: "nominatim-two" })] }} now={NOW} />);
    expect(chipOf("Language models")).toHaveClass("chip_good");
    expect(chipOf("OpenStreetMap Overpass")).toHaveClass("chip_danger");
    expect(chipOf("data.gov.uk")).toHaveClass("chip_warn");
    expect(chipOf("nominatim-two")).toHaveClass("chip_neutral");
    expect(chipOf("nominatim-two")).toHaveTextContent("Waiting for the first check");
  });

  test("an item that worked before and has a query issue now says when it last worked", () => {
    render(<StatusRow status={{ lastRound: CHECKED, items: [
      source("hub.arcgis.com", "ArcGIS Hub Open Data", {
        state: "query_issue", reason: "no_results", lastOnline: at(12, 4, 9, 30),
      }),
      source("data.cityofchicago.org", "City of Chicago Data Portal", {
        state: "query_issue", reason: "unreadable", lastOnline: null,
      }),
    ] }} now={NOW} />);
    expect(chipOf("ArcGIS Hub Open Data")).toHaveTextContent("Query issue, last worked 09:30");
    expect(chipOf("City of Chicago Data Portal")).toHaveTextContent("Query issue, not working since checks began");
  });

  test("in the drawer the cards stack and the caption is shorter", () => {
    render(<StatusRow status={BOARD} now={NOW} compact />);
    expect(screen.getByTestId("monitor-status-caption")).toHaveTextContent("9 of 12 online; last check 17:05");
    expect(screen.getByTestId("monitor-status-curio").parentElement).toHaveClass("stacked");
  });

  test("on the page the cards sit side by side", () => {
    render(<StatusRow status={BOARD} now={NOW} />);
    expect(screen.getByTestId("monitor-status-curio").parentElement).toHaveClass("cards");
  });

  test("the drawer's monitor is the compact one, the page's is not", () => {
    const read = (name: string) => fs.readFileSync(path.join(__dirname, "../../pages/monitor", name), "utf8");
    expect(read("MonitorDrawer.tsx")).toMatch(/<MonitorContent\b[^>]*\bcompact\b/);
    expect(read("MonitorPage.tsx")).not.toMatch(/<MonitorContent\b[^>]*\bcompact\b/);
  });

  test("before the first check every item waits, and language models with no endpoint file are not set up", () => {
    render(<StatusRow status={FIRST_CHECK} now={NOW} />);
    expect(screen.getByTestId("monitor-status-caption")).toHaveTextContent("First check running");
    expect(rowsOf(screen.getByTestId("monitor-status-curio"))).toEqual([
      ["Language models", "Not set up"],
      ["Web search", "Waiting for the first check"],
      ["OpenStreetMap Overpass", "Waiting for the first check"],
    ]);
    expect(rowsOf(screen.getByTestId("monitor-status-discovery"))).toEqual([
      ["City of Chicago Data Portal", "Waiting for the first check"],
    ]);
  });

  test("the count leaves out what is not set up", () => {
    render(<StatusRow status={{ lastRound: CHECKED, items: [
      item({ id: "llm", state: "not_set_up", lastOnline: null, lastChecked: null, since: null }),
      item({ id: "web_search" }),
      OVERPASS,
    ] }} now={NOW} />);
    expect(screen.getByTestId("monitor-status-caption")).toHaveTextContent(
      "1 of 2 online. Checked every hour; last check 17:05."
    );
  });

  test("a group with no item shows no card", () => {
    render(<StatusRow status={{ lastRound: CHECKED, items: [item({ id: "llm" })] }} now={NOW} />);
    expect(screen.queryByTestId("monitor-status-discovery")).not.toBeInTheDocument();
  });
});

describe("the hover cards", () => {
  test("data.gov.uk's, a query issue", () => {
    expect(linesOfCard(DATA_GOV_UK)).toEqual([
      "data.gov.uk",
      "Query issue: the site answers, but Curio cannot read the answer",
      "Last worked Dec 3, 09:12 (1 d 8 h ago)",
      "Last checked 17:05",
      "Used for Discovery Catalog search and downloads",
    ]);
  });

  test("Overpass's, offline, with the source it stands for", () => {
    expect(linesOfCard(OVERPASS)).toEqual([
      "OpenStreetMap Overpass",
      "Offline: no answer",
      "Last online 14:05 (3 h 37 min ago)",
      "Last checked 17:05",
      "Used for OSM loads in Autark maps and JavaScript nodes, and the OpenStreetMap source",
    ]);
  });

  test("GeoSampa's, never online since checks began", () => {
    expect(linesOfCard(GEOSAMPA)).toEqual([
      "GeoSampa",
      "Offline: timed out",
      "Not online since checks began, 16:05",
      "Last checked 17:05",
      "Used for Discovery Catalog search and downloads",
    ]);
  });

  test("a host of several sources names them", () => {
    expect(linesOfCard(URBANTK)).toEqual([
      "data.urbantk.org",
      "Online",
      "Last checked 17:05",
      "Used for Discovery Catalog search and downloads: SAGE-IDOT rail crossings and SideSeeing street captures",
    ]);
  });

  test("each reason in its words", () => {
    const stateOf = (fields: Partial<MonitorStatusItem>) => linesOfCard(item({ id: "web_search", ...fields }))[1];
    expect(stateOf({ state: "offline", reason: "http_status", httpStatus: 503 })).toBe("Offline: HTTP 503");
    expect(stateOf({ state: "query_issue", reason: "no_results" })).toBe(
      "Query issue: the site answers, but sends no results"
    );
    expect(linesOfCard(item({ id: "llm", state: "offline", reason: "endpoints", failed: 1, of: 3 }))[1]).toBe(
      "Offline: 1 of 3 endpoints did not answer"
    );
  });

  test("a query issue that never worked says since when it was checked", () => {
    expect(linesOfCard(source("hub.arcgis.com", "ArcGIS Hub Open Data", {
      state: "query_issue", reason: "unreadable", lastOnline: null,
    }))).toEqual([
      "ArcGIS Hub Open Data",
      "Query issue: the site answers, but Curio cannot read the answer",
      "Not working since checks began, Dec 1, 00:05",
      "Last checked 17:05",
      "Used for Discovery Catalog search and downloads",
    ]);
  });

  test("before the first check, and not set up", () => {
    expect(linesOfCard(waiting({ id: "nominatim" }))).toEqual([
      "OpenStreetMap Nominatim",
      "Waiting for the first check",
      "Used for the place search of area fields and named areas in OSM loads",
    ]);
    expect(linesOfCard(FIRST_CHECK.items[0])).toEqual([
      "Language models",
      "Not set up",
      "No LLM endpoint file",
      "Used for agent runs on Curio's own models",
    ]);
  });

  test("Hugging Face's names the sources it stands for", () => {
    const lines = linesOfCard(BOARD.items[4]);
    expect(lines[lines.length - 1]).toBe(
      "Used for the model weights a node downloads on its first run, and the Hugging Face documentation " +
        "images and Hugging Face models sources"
    );
  });

  test("a row shows its card through the one Curio tooltip, never a title", () => {
    render(<StatusRow status={BOARD} now={NOW} />);
    const row = screen.getByText("data.gov.uk").closest('[data-testid="monitor-status-item"]') as HTMLElement;
    expect(row).not.toHaveAttribute("title");
    expect(row).toHaveAttribute("tabindex", "0");
    const id = row.getAttribute("data-tooltip-content") as string;
    expect(id).toBeTruthy();
    const { container } = render(<>{tooltipStore.registered(id)}</>);
    expect(cardLines(container)[1]).toBe("Query issue: the site answers, but Curio cannot read the answer");
  });
});

describe("the row's times", () => {
  test("today's read as a clock, an earlier day's with its date, another year's with its year", () => {
    expect(formatWhen(at(12, 4, 14, 5), NOW)).toBe("14:05");
    expect(formatWhen(at(12, 3, 9, 12), NOW)).toBe("Dec 3, 09:12");
    expect(formatWhen(new Date(2025, 11, 31, 23, 59).toISOString(), NOW)).toBe("Dec 31, 2025, 23:59");
  });

  test("how long ago, in minutes, hours and days", () => {
    expect(formatAgo(at(12, 4, 17, 41, 30), NOW)).toBe("less than 1 min ago");
    expect(formatAgo(at(12, 4, 17, 5), NOW)).toBe("37 min ago");
    expect(formatAgo(at(12, 4, 14, 42), NOW)).toBe("3 h ago");
    expect(formatAgo(at(12, 4, 14, 5), NOW)).toBe("3 h 37 min ago");
    expect(formatAgo(at(12, 3, 9, 12), NOW)).toBe("1 d 8 h ago");
    expect(formatAgo(at(12, 2, 17, 42), NOW)).toBe("2 d ago");
  });
});
