/**
 * The plan line's pure vocabulary and derivations (memo dev/142, F4, split
 * out of `AgentBuilderStrip.tsx`): the line's words and its one action, the
 * running line's detail, whether a landed plan has nodes left to build, the
 * order the plan's nodes read in, and the remedy de-duplication. The line says
 * where the plan stands in one count, and names the node a pause or a failure
 * is about; each node's own state is on its row of the plan's card.
 */
import type { AgentBuilderSession, AgentProposalSummary, AgentRemedy, AgentSolveWave } from "../../../../services/agents";
import { isBuiltNode } from "../../../../services/agents/planBuild";

/** The plan line's one action, or none while a build nobody can stop runs. */
export type PlanMainAction =
  | "solve"
  | "stop-solve"
  | "stop-build"
  | "resume"
  | "show-sources"
  | "open-finder"
  | "run"
  | null;

/** Which action the plan line holds: Stop while a batch or a build runs and
 *  can be stopped; Show its sources while a node waits for the person's pick
 *  of its source, which goes on by itself once made; Open its Dataset Finder
 *  while a node, its Finder having found no usable source, waits for the
 *  person's ask in that Finder's chat for another search, whose card's pick
 *  goes on the same way; Resume when a build paused on anything else; Run
 *  workflow once the plan is ready; else Solve (or its Retry, or Solving…
 *  while a batch nobody can stop runs). A running build offers no Solve: it
 *  would run over the same nodes. */
export function mainActionOf(opts: {
  solveRunning: boolean;
  canStopSolve: boolean;
  building: boolean;
  canStopBuild: boolean;
  waitsForPick: boolean;
  waitsForSearch?: boolean;
  paused: boolean;
  phase: string;
}): PlanMainAction {
  if (opts.solveRunning) return opts.canStopSolve ? "stop-solve" : "solve";
  if (opts.building) return opts.canStopBuild ? "stop-build" : null;
  if (opts.waitsForPick) return "show-sources";
  if (opts.waitsForSearch) return "open-finder";
  if (opts.paused) return "resume";
  return opts.phase === "ready" ? "run" : "solve";
}

/** The line's words while nothing runs: the phase, in bold; then, after a
 *  dot, either a count (`muted`), or the node it is about (`subject`) and
 *  what of it (`predicate`, in the *tone* of a wait or a failure); and last,
 *  a node that waits for the person's pick while others can still go on
 *  (`waits`, in the wait's tone). */
export interface PlanLineWords {
  phase: string;
  muted?: string;
  subject?: string;
  predicate?: string;
  tone?: "warn" | "fail";
  waits?: string;
  /** After a dot, beside nodes that wait for a pick: the loaders whose
   *  Finder found no usable source, which wait for the person's ask in its
   *  chat for another search (in the wait's tone). */
  search?: string;
  /** Last, after a dot: the loaders whose source was added while a pick
   *  still waits, and what builds them. */
  also?: string;
}

/** Why a build paused, as the line names it. */
export interface PauseView {
  /** `pick`: nodes wait for the person's pick of their source; `search`:
   *  for the person's ask for another search, their Finders having found no
   *  usable source; `download` and `install`: for a source picked; `add`: for
   *  an endpoint picked, which is added and downloads nothing; `added`:
   *  nothing but loaders whose source came while no run went on, which
   *  Resume builds; `failed`: a node's check failed; `other`: anything else,
   *  said in the server's words. */
  kind: "pick" | "search" | "download" | "add" | "install" | "added" | "failed" | "other";
  /** The nodes it is about, by name, in plan order. */
  names: string[];
  /** The loaders of a pause for sources whose source was added, by name,
   *  beside the ones it still waits for. */
  added?: string[];
  /** The server's words, for `other`. */
  message?: string;
}

/** "A", "A and B", "A, B and C". */
function listed(names: string[]): string {
  return names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** The loaders whose source was added, as the line names them: "the source
 *  of A", "the sources of A and B". */
function addedSources(names: string[]): { subject: string; predicate: string } {
  return names.length === 1
    ? { subject: `the source of ${names[0]}`, predicate: "was added" }
    : { subject: `the sources of ${listed(names)}`, predicate: "were added" };
}

/** What the line says of loaders whose source was added while a pick still
 *  waits, which holds Resume off: their rows' Solves build them. */
function addedBesidePicks(names: string[]): string {
  const { subject, predicate } = addedSources(names);
  return `${subject} ${predicate}: ${names.length === 1 ? "its row's Solve builds it" : "their rows' Solves build them"}`;
}

/** How many of *n* things, "1 node", "3 nodes". */
export function plural(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

/** The nodes a line names: one by its name, several by their count. */
function named(names: string[]): { subject: string; several: boolean } {
  return names.length === 1 ? { subject: names[0], several: false } : { subject: plural(names.length, "node"), several: true };
}

/** What the line says of loaders whose Dataset Finder, named *finder*,
 *  found no usable source: "CPL branches needs a source: ask its Dataset
 *  Finder for another search", "2 nodes need a source: ask each one's Dataset
 *  Finder for another search". */
function searchWords(names: string[], finder: string): { subject: string; predicate: string } {
  const { subject, several } = named(names);
  return several
    ? { subject, predicate: `need a source: ask each one's ${finder} for another search` }
    : { subject, predicate: `needs a source: ask its ${finder} for another search` };
}

/**
 * The plan line's words while nothing runs: "Planned · 3 nodes", "Planned ·
 * 2 of 3 built" once some are built, "Ready · 3 nodes built", "Paused · CPL
 * branches needs a source", "Paused · CPL
 * branches failed", "Failed · 2 nodes", "Stopped · 2 left", "Interrupted · 2
 * left". A pause or a failure names its node, or counts them when several.
 * Nodes that wait for the person's pick pause the plan when no other node is
 * left to build (*pickBlocksAll*); else the line ends with them. Loaders
 * whose Dataset Finder found no usable source (*waitingForSearch*) wait the
 * same way, for the person's ask in that Finder's chat for another search,
 * which the line says to make, after the picks when nodes wait for both. A
 * pause's loaders whose source was added (*added*) are said as "Paused · the
 * source of CPL branches was added", which Resume builds; while a pick or a
 * search still waits, Resume is off, and the line ends with them and their
 * rows' Solves.
 */
export function planLineWords(opts: {
  phase: string;
  /** Nodes that wait for the person's pick of their source, by name. */
  waitingForPick: string[];
  /** Loaders that wait for the person's ask for another search, by name. */
  waitingForSearch?: string[];
  /** The name of the Finder the line says to ask for that search. */
  finder?: string;
  /** Every node left to build waits for a pick or a search. */
  pickBlocksAll: boolean;
  pause: PauseView | null;
  /** The pause's loaders whose source was added, by name. */
  added?: string[];
  /** Nodes whose Solve failed, by name. */
  failed: string[];
  /** How the last batch session ended: stopped, budget, blocked or held. */
  ended: string | null;
  /** This line's build was stopped, and nothing ran since. */
  buildStopped: boolean;
  /** The plan's nodes, and how many of them are not built yet. */
  nodes: number;
  left: number;
}): PlanLineWords {
  const { waitingForPick, pickBlocksAll } = opts;
  const added = opts.added ?? [];
  const searching = opts.waitingForSearch ?? [];
  const search = searching.length > 0 ? searchWords(searching, opts.finder || "Dataset Finder") : null;
  const also = added.length > 0 ? { also: addedBesidePicks(added) } : {};
  const besidePause = { ...opts, pause: opts.pause?.kind === "added" ? null : opts.pause };
  if (waitingForPick.length > 0) {
    const { subject, several } = named(waitingForPick);
    const predicate = several ? "need a source" : "needs a source";
    const searched = search ? { search: `${search.subject} ${search.predicate}` } : {};
    if (pickBlocksAll) return { phase: "Paused", subject, predicate, tone: "warn", ...searched, ...also };
    return { ...lineWordsBesidePicks(besidePause), waits: `${subject} ${predicate}`, ...searched, ...also };
  }
  if (search) {
    if (pickBlocksAll) return { phase: "Paused", ...search, tone: "warn", ...also };
    return { ...lineWordsBesidePicks(besidePause), waits: `${search.subject} ${search.predicate}`, ...also };
  }
  if (added.length > 0) {
    // The pause stands for loaders whose source was added: Resume builds
    // them, and what else it still waits for comes after.
    const rest = opts.pause && opts.pause.kind !== "added" ? lineWordsBesidePicks(opts) : null;
    const said = rest?.subject && rest.predicate ? { waits: `${rest.subject} ${rest.predicate}` } : {};
    return { phase: "Paused", ...addedSources(added), ...said };
  }
  return lineWordsBesidePicks(opts);
}

/** The line's words but for nodes that wait for a pick. */
function lineWordsBesidePicks(opts: {
  phase: string;
  pause: PauseView | null;
  failed: string[];
  ended: string | null;
  buildStopped: boolean;
  nodes: number;
  left: number;
}): PlanLineWords {
  const { phase, pause, failed, ended, buildStopped, nodes, left } = opts;
  if (pause) {
    const { subject, several } = named(pause.names);
    switch (pause.kind) {
      case "failed":
        return { phase: "Paused", subject, predicate: "failed", tone: "fail" };
      case "download":
        return { phase: "Paused", subject, predicate: several ? "wait for their downloads" : "waits for its download", tone: "warn" };
      case "add":
        return {
          phase: "Paused",
          subject,
          predicate: several ? "wait for their sources to be added" : "waits for its source to be added",
          tone: "warn",
        };
      case "install":
        return { phase: "Paused", subject, predicate: several ? "need their datasets installed" : "needs its dataset installed", tone: "warn" };
      case "pick":
        return { phase: "Paused", subject, predicate: several ? "need a source" : "needs a source", tone: "warn" };
      default:
        return { phase: "Paused", predicate: pause.message ?? "", tone: "warn" };
    }
  }
  if (phase === "interrupted") return { phase: "Interrupted", muted: `${left} left` };
  if (failed.length > 0) {
    return { phase: "Failed", subject: named(failed).subject, tone: "fail" };
  }
  if (left > 0 && phase !== "ready") {
    if (ended === "blocked") return { phase: "Stopped", predicate: "a specialist must be installed first", tone: "warn" };
    // Every node left waited after a node with no code that the Solve does
    // not build; its reason, in the line's tooltip, names them.
    if (ended === "held") return { phase: "Stopped", predicate: "nothing left can move", tone: "warn" };
    if (ended === "stopped" || buildStopped) return { phase: "Stopped", muted: `${left} left` };
    if (ended === "budget") return { phase: "Out of time", muted: `${left} left` };
  }
  if (phase === "ready") return { phase: "Ready", muted: `${plural(nodes, "node")} built` };
  if (phase === "idle") return { phase: "No plan yet" };
  // One count: the plan's nodes, or once some are built, how many of them.
  return { phase: "Planned", muted: left > 0 && left < nodes ? builtCount(nodes - left, nodes) : plural(nodes, "node") };
}

/** Whether *plan*, the plan the agent landed, has a node left to build: one
 * the line does not count as built (`isBuiltNode`), by its ledger state or by
 * its run, *runs* the live batch's over the record's. A plan the line calls
 * Ready has none, so Build & validate and Step have nothing to offer it. */
export function planLeftToBuild(
  plan: AgentProposalSummary | null | undefined,
  session: Pick<AgentBuilderSession, "nodeStates" | "nodeIds">,
  runs: Record<string, string> = {},
): boolean {
  if (!plan || plan.tool !== "dataflow.plan.write" || plan.status !== "applied") return false;
  const states = session.nodeStates ?? {};
  return (plan.appliedRefs ?? []).some((ref) => {
    const nodeId = plan.nodeIds?.[ref] ?? session.nodeIds?.[ref];
    return !isBuiltNode(states[ref], nodeId ? runs[nodeId] : undefined);
  });
}

/** The order the plan's nodes read in: the plan's own, as its card lists its
 * nodes; then each node it does not list, an earlier plan's, in the canvas's
 * order; then any other by id. The session's runs come keyed by node id, in
 * an order that says nothing of the plan: the server's answer sorts them by
 * their keys. */
export function inPlanOrder<T>(
  entries: Array<[string, T]>,
  plan: AgentProposalSummary | null | undefined,
  canvasIds: string[],
): Array<[string, T]> {
  const order = [...(plan?.appliedRefs ?? []).map((ref) => plan?.nodeIds?.[ref]), ...canvasIds];
  const rank = (nodeId: string) => {
    const at = order.indexOf(nodeId);
    return at < 0 ? order.length : at;
  };
  return [...entries].sort(([a], [b]) => rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0));
}

/** A node's run states while its Solve works on it. */
export const AT_WORK_RUNS = new Set(["solving", "generating", "verifying", "fixing"]);

/** What a node at work does now, in words, on its row's and the line's
 *  tooltip. */
export const AT_WORK_WORDS: Record<string, string> = {
  solving: "solving it",
  generating: "writing its code",
  verifying: "running it in the sandbox",
  fixing: "the run failed: fixing it",
};

/** The running line's count: "0 of 3 built". */
export function builtCount(built: number, nodes: number): string {
  return `${built} of ${nodes} built`;
}

/** dev/118: the batch's wave in words, for Show run details: "wave 2 of 3: 4
 *  nodes"; null with one wave. */
export function waveWords(solveWave: AgentSolveWave | undefined): string | null {
  return solveWave && solveWave.of > 1
    ? `wave ${solveWave.wave} of ${solveWave.of}: ${plural(solveWave.nodeIds.length, "node")}`
    : null;
}

/** dev/131: the pass line while the session runs, for Show run details. */
export function passLineText(pass: number, unresolved: number, userBlocked: number): string {
  return (
    `Managing the dataflow: pass ${pass}` +
    (unresolved ? ` · ${plural(unresolved, "node")} left` : "") +
    (userBlocked ? ` · waiting for you on ${plural(userBlocked, "node")}` : "")
  );
}

/** dev/116: one action per host, whatever the number of nodes that need it. */
export function remediesByHost(solveRemedies: Record<string, AgentRemedy> | undefined): AgentRemedy[] {
  return Object.values(solveRemedies ?? {}).filter(
    (r, i, all) => r && r.host && all.findIndex((o) => o.kind === r.kind && o.host === r.host) === i,
  );
}

/** One line per DISTINCT text (six identical node failures → one line). */
export function distinctLines(byNode: Record<string, string> | undefined): string[] {
  return Array.from(new Set(Object.values(byNode ?? {}).filter(Boolean)));
}
