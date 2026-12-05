/**
 * The status row's words: what each code `/api/monitor`'s `status` sends
 * (`monitor/status.py`, `common/service_checks.py`) reads as, and how its
 * times read. The one place they live: the row, its hover cards and the
 * diagnostics bundle say them through these functions.
 *
 * Times are in the browser's time zone: today's read "14:05", an earlier
 * day's "Dec 3, 09:12". A hover card adds how long ago, "(3 h 37 min ago)".
 * Every function that reads a time takes *now*, so a test fixes it.
 */
import type { MonitorStatus, MonitorStatusItem } from "../../api/monitorApi";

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

/** The colour of an item's chip, which its words always say too. */
export function statusTone(item: MonitorStatusItem): StatusTone {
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

/** The words of an item's chip. */
export function chipText(item: MonitorStatusItem, now: Date): string {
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

/** The hover card's line of what the check found. */
export function stateLine(item: MonitorStatusItem): string {
  switch (item.state) {
    case "online":
      return ONLINE;
    case "offline":
      switch (item.reason) {
        case "no_answer":
          return `${OFFLINE}: no answer`;
        case "timed_out":
          return `${OFFLINE}: timed out`;
        case "http_status":
          return item.httpStatus ? `${OFFLINE}: HTTP ${item.httpStatus}` : OFFLINE;
        case "endpoints":
          return item.failed != null && item.of != null
            ? `${OFFLINE}: ${item.failed} of ${item.of} endpoints did not answer`
            : OFFLINE;
        default:
          return OFFLINE;
      }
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

/** The hover card's line of when the item last worked, or why it is not set
 *  up; null for neither. */
export function timeLine(item: MonitorStatusItem, now: Date): string | null {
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

/** The hover card's line of when the item was last checked, or null. */
export function checkedLine(item: MonitorStatusItem, now: Date): string | null {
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
