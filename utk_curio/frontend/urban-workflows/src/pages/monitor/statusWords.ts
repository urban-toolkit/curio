/**
 * The status row's words, and the AI row's under it: what each code
 * `/api/monitor`'s `status` sends (`monitor/status.py`,
 * `common/service_checks.py`) reads as, and how its times read. The one
 * place they live: the rows, their hover cards and the diagnostics bundle
 * say them through these functions. A model of the AI row carries the state
 * fields an item does, so the chip, tone and time words are the same
 * functions for both.
 *
 * Times are in the browser's time zone: today's read "14:05", an earlier
 * day's "Dec 3, 09:12". A hover card adds how long ago, "(3 h 37 min ago)".
 * Every function that reads a time takes *now*, so a test fixes it.
 */
import type {
  MonitorStatus,
  MonitorStatusFields,
  MonitorStatusItem,
  MonitorStatusModel,
} from "../../api/monitorApi";

export type StatusTone = "good" | "warn" | "danger" | "neutral";

/** The names of Curio's own services, by their ids. A Discovery item's name
 *  comes with it. */
const SERVICE_NAMES: Record<string, string> = {
  llm: "Language models",
  web_search: "Web search",
  overpass: "OpenStreetMap Overpass",
  nominatim: "OpenStreetMap Nominatim",
  hugging_face: "Hugging Face",
};

/** What each of Curio's own services is used for, before the shipped
 *  sources it stands for. */
const USED_FOR: Record<string, string> = {
  llm: "Used for agent runs on Curio's own models",
  web_search: "Used for the agents' web searches",
  overpass: "Used for OSM loads in Autark maps and JavaScript nodes",
  nominatim: "Used for the place search of area fields and named areas in OSM loads",
  hugging_face: "Used for the model weights a node downloads on its first run",
};

const DISCOVERY_USED_FOR = "Used for Discovery Catalog search and downloads";

/** Why one of Curio's own services is not set up. */
const NOT_SET_UP_WHY: Record<string, string> = {
  llm: "No LLM endpoint file",
  web_search: "No search URL web search can ask",
};

export const GROUP_TITLES: Record<MonitorStatusItem["group"], string> = {
  curio: "Curio's services",
  discovery: "Discovery sources",
};

export const STATUS_HEADING = "Status";
export const ONLINE = "Online";
export const OFFLINE = "Offline";
export const QUERY_ISSUE = "Query issue";
export const WAITING = "Waiting for the first check";
export const NOT_SET_UP = "Not set up";
export const FIRST_CHECK_RUNNING = "First check running";

export const AI_HEADING = "AI";
/** The AI row's columns, in order. */
export const AI_COLUMNS = {
  model: "Model",
  status: "Status",
  inputTokens: "Input tokens",
  outputTokens: "Output tokens",
  requests: "Requests",
  failed: "Failed",
} as const;
/** The mark beside Curio's default model. */
export const CURIO_DEFAULT = "Curio default";
const MODEL_UNREADABLE = `${QUERY_ISSUE}: the model answers, but Curio cannot read the answer`;
const DEFAULT_MODEL_USED_FOR = "Used for agent runs; Curio's default, the model guests and new accounts answer with";
const MODEL_USED_FOR = "Used for agent runs of accounts that pick it in API Settings";
/** What the AI row's figures cover, after its caption's count. */
const AI_FIGURES = "Tokens, requests and failed over the last 7 days.";
const AI_FIGURES_COMPACT = "figures over 7 days";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const pad = (n: number) => String(n).padStart(2, "0");

function parsed(iso: string): Date | null {
  const at = new Date(iso);
  return Number.isNaN(at.getTime()) ? null : at;
}

/** *iso* in the browser's time zone: "14:05" on *now*'s day, else
 *  "Dec 3, 09:12", with its year when that is not *now*'s. */
export function formatWhen(iso: string, now: Date): string {
  const at = parsed(iso);
  if (!at) return "";
  const clock = `${pad(at.getHours())}:${pad(at.getMinutes())}`;
  const sameDay =
    at.getFullYear() === now.getFullYear() && at.getMonth() === now.getMonth() && at.getDate() === now.getDate();
  if (sameDay) return clock;
  const year = at.getFullYear() === now.getFullYear() ? "" : `, ${at.getFullYear()}`;
  return `${MONTHS[at.getMonth()]} ${at.getDate()}${year}, ${clock}`;
}

/** How long before *now* *iso* was: "37 min ago", "3 h 37 min ago",
 *  "1 d 8 h ago". */
export function formatAgo(iso: string, now: Date): string {
  const at = parsed(iso);
  if (!at) return "";
  const minutes = Math.max(0, Math.floor((now.getTime() - at.getTime()) / 60000));
  if (minutes < 1) return "less than 1 min ago";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return minutes % 60 ? `${hours} h ${minutes % 60} min ago` : `${hours} h ago`;
  const days = Math.floor(hours / 24);
  return hours % 24 ? `${days} d ${hours % 24} h ago` : `${days} d ago`;
}

/** "A", "A and B", "A, B and C". */
function listed(words: string[]): string {
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

/** The name an item shows. */
export function itemName(item: MonitorStatusItem): string {
  return item.group === "curio" ? SERVICE_NAMES[item.id] ?? item.id : item.name ?? item.id;
}

/** The colour of an item's chip, or a model's, which its words always say too. */
export function statusTone(item: MonitorStatusFields): StatusTone {
  switch (item.state) {
    case "online":
      return "good";
    case "offline":
      return "danger";
    case "query_issue":
      return "warn";
    default:
      return "neutral";
  }
}

/** The words of an item's chip, or a model's. */
export function chipText(item: MonitorStatusFields, now: Date): string {
  switch (item.state) {
    case "online":
      return ONLINE;
    case "offline":
      return item.lastOnline
        ? `${OFFLINE}, last online ${formatWhen(item.lastOnline, now)}`
        : `${OFFLINE}, not online since checks began`;
    case "query_issue":
      return item.lastOnline
        ? `${QUERY_ISSUE}, last worked ${formatWhen(item.lastOnline, now)}`
        : `${QUERY_ISSUE}, not working since checks began`;
    case "not_set_up":
      return NOT_SET_UP;
    default:
      return WAITING;
  }
}

/** An offline check's line, an item's or a model's: why, in words.
 *  *endpoints* is the language models item's count of endpoints offline,
 *  "1 of 2", or null. */
function offlineLine(found: MonitorStatusFields, endpoints: string | null): string {
  switch (found.reason) {
    case "no_answer":
      return `${OFFLINE}: no answer`;
    case "timed_out":
      return `${OFFLINE}: timed out`;
    case "http_status":
      return found.httpStatus ? `${OFFLINE}: HTTP ${found.httpStatus}` : OFFLINE;
    case "endpoints":
      return endpoints ? `${OFFLINE}: ${endpoints} endpoints offline` : OFFLINE;
    default:
      return OFFLINE;
  }
}

/** The hover card's line of what the check found. */
export function stateLine(item: MonitorStatusItem): string {
  switch (item.state) {
    case "online":
      return ONLINE;
    case "offline":
      return offlineLine(item, item.failed != null && item.of != null ? `${item.failed} of ${item.of}` : null);
    case "query_issue":
      switch (item.reason) {
        case "unreadable":
          return `${QUERY_ISSUE}: the site answers, but Curio cannot read the answer`;
        case "no_results":
          return `${QUERY_ISSUE}: the site answers, but sends no results`;
        default:
          return QUERY_ISSUE;
      }
    case "not_set_up":
      return NOT_SET_UP;
    default:
      return WAITING;
  }
}

/** The hover card's line of when the item, or the model, last worked, or why
 *  it is not set up; null for neither. */
export function timeLine(item: MonitorStatusFields, now: Date): string | null {
  const since = item.since ? `, ${formatWhen(item.since, now)}` : "";
  switch (item.state) {
    case "offline":
      return item.lastOnline
        ? `Last online ${formatWhen(item.lastOnline, now)} (${formatAgo(item.lastOnline, now)})`
        : `Not online since checks began${since}`;
    case "query_issue":
      return item.lastOnline
        ? `Last worked ${formatWhen(item.lastOnline, now)} (${formatAgo(item.lastOnline, now)})`
        : `Not working since checks began${since}`;
    case "not_set_up":
      return NOT_SET_UP_WHY[item.id] ?? null;
    default:
      return null;
  }
}

/** The hover card's line of when the item, or the model, was last checked,
 *  or null. */
export function checkedLine(item: MonitorStatusFields, now: Date): string | null {
  if (item.state === "waiting" || item.state === "not_set_up" || !item.lastChecked) return null;
  return `Last checked ${formatWhen(item.lastChecked, now)}`;
}

/** The hover card's line of what the item is used for, with the shipped
 *  Discovery sources it stands for. */
export function usedForLine(item: MonitorStatusItem): string {
  if (item.group === "discovery") {
    const others = item.sources.filter((source) => source !== item.name);
    return others.length ? `${DISCOVERY_USED_FOR}: ${listed(item.sources)}` : DISCOVERY_USED_FOR;
  }
  const use = USED_FOR[item.id] ?? "";
  if (item.sources.length === 0) return use;
  const noun = item.sources.length === 1 ? "source" : "sources";
  return `${use}, and the ${listed(item.sources)} ${noun}`;
}

/** The items a count of the row counts: those set up. */
function counted(status: MonitorStatus): MonitorStatusItem[] {
  return status.items.filter((item) => item.state !== "not_set_up");
}

/** The line beside the row's heading: how many items are online and when
 *  the last check ran, shorter in the drawer (*compact*); before the first
 *  check, that it is running. */
export function statusCaption(status: MonitorStatus, now: Date, compact = false): string {
  if (!status.lastRound) return FIRST_CHECK_RUNNING;
  const items = counted(status);
  const online = items.filter((item) => item.state === "online").length;
  const when = formatWhen(status.lastRound, now);
  return compact
    ? `${online} of ${items.length} online; last check ${when}`
    : `${online} of ${items.length} online. Checked every hour; last check ${when}.`;
}

/** One line per item, for the diagnostics bundle: its name, its chip's
 *  words, and why. */
export function statusSummary(status: MonitorStatus, now: Date): string[] {
  return status.items.map((item) => {
    const why = item.state === "offline" || item.state === "query_issue" ? ` (${stateLine(item)})` : "";
    return `- ${itemName(item)}: ${chipText(item, now)}${why}`;
  });
}

/** A model's hover card line of what its check found: an item's words, but
 *  a query issue's, which names the model. */
export function modelStateLine(model: MonitorStatusModel): string {
  switch (model.state) {
    case "online":
      return ONLINE;
    case "offline":
      return offlineLine(model, null);
    case "query_issue":
      return model.reason === "unreadable" ? MODEL_UNREADABLE : QUERY_ISSUE;
    case "not_set_up":
      return NOT_SET_UP;
    default:
      return WAITING;
  }
}

/** A model's hover card line of what it is used for. */
export function modelUsedForLine(model: MonitorStatusModel): string {
  return model.default ? DEFAULT_MODEL_USED_FOR : MODEL_USED_FOR;
}

/** The line beside the AI row's heading: how many models are online, when
 *  the last check ran and what the figures cover, shorter in the drawer
 *  (*compact*); before the first check of its models, that it is running:
 *  before the row's first round, and while every model still waits, as
 *  models a new endpoint file named do until a round checks them. */
export function aiCaption(status: MonitorStatus, now: Date, compact = false): string {
  const models = status.models ?? [];
  const waiting = models.length > 0 && models.every((model) => model.state === "waiting");
  if (!status.lastRound || waiting) {
    return compact ? `${FIRST_CHECK_RUNNING}; ${AI_FIGURES_COMPACT}` : `${FIRST_CHECK_RUNNING}. ${AI_FIGURES}`;
  }
  const online = models.filter((model) => model.state === "online").length;
  const when = formatWhen(status.lastRound, now);
  return compact
    ? `${online} of ${models.length} online; last check ${when}; ${AI_FIGURES_COMPACT}`
    : `${online} of ${models.length} online. Checked every hour; last check ${when}. ${AI_FIGURES}`;
}

/** One line per model, for the diagnostics bundle: its name, Curio's
 *  default marked, its chip's words, and why. */
export function aiSummary(status: MonitorStatus, now: Date): string[] {
  return (status.models ?? []).map((model) => {
    const why = model.state === "offline" || model.state === "query_issue" ? ` (${modelStateLine(model)})` : "";
    const mark = model.default ? ` (${CURIO_DEFAULT})` : "";
    return `- ${model.name}${mark}: ${chipText(model, now)}${why}`;
  });
}
